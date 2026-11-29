import csv
import io
from decimal import Decimal

from sqlalchemy import literal, select

from app import models as m
from app import repository as dr
from app import retake_repository as rr
from app.database import transaction
from app.errors import forbidden, invalid
from app.schemas import Role
from app.security import utcnow


def check_scope(actor, department_id):
    if actor.role not in (Role.SCHOOL_ADMIN, Role.DEPARTMENT_ADMIN):
        raise forbidden()
    if actor.role == Role.DEPARTMENT_ADMIN:
        if department_id is not None and department_id != actor.department_id:
            raise forbidden()
        return actor.department_id
    return department_id


def metrics(rows):
    deferrals = [r for r in rows if r["source"] == "DEFERRAL"]
    retakes = [r for r in rows if r["source"] == "RETAKE"]
    scores = [r["archive_score"] for r in retakes if r["archive_score"] is not None]
    passed = sum(score >= 60 for score in scores)
    return {
        "deferrals": len(deferrals),
        "deferralsApproved": sum(r["status"] in ("APPROVED", "SCHEDULED") for r in deferrals),
        "retakes": len(retakes),
        "pendingReview": sum(r["status"].endswith("_REVIEW") for r in rows),
        "rejected": sum(r["status"] == "REJECTED" for r in rows),
        "retakesEnrolled": sum(r["status"] in ("ENROLLED", "GRADED", "ARCHIVED") for r in retakes),
        "archived": len(scores),
        "passed": passed,
        "passRate": round(passed / len(scores) * 100, 2) if scores else None,
        "averageScore": float((sum(scores, Decimal(0)) / len(scores)).quantize(Decimal("0.01")))
        if scores
        else None,
    }


def report(
    engine,
    actor,
    *,
    department_id=None,
    course_id=None,
    term=None,
    created_from=None,
    created_to=None,
    dimension="department",
):
    department_id = check_scope(actor, department_id)
    if dimension not in ("department", "course", "term"):
        raise invalid("统计维度不存在")
    if created_from and created_to and created_from >= created_to:
        raise invalid("统计结束时间必须晚于开始时间")
    with transaction(engine) as connection:
        queries = []
        for source, table, joins, student, term_column in [
            ("DEFERRAL", m.applications, dr.application_from, dr.student, m.offerings.c.term),
            (
                "RETAKE",
                m.retakes,
                rr.application_from.outerjoin(
                    m.retake_grades, m.retake_grades.c.enrollment_id == m.retake_enrollments.c.id
                ).outerjoin(m.grade_archives, m.grade_archives.c.grade_id == m.retake_grades.c.id),
                rr.student,
                m.academic_terms.c.name,
            ),
        ]:
            query = select(
                table.c.id,
                table.c.status,
                literal(source).label("source"),
                m.departments.c.id.label("department_id"),
                m.departments.c.name.label("department"),
                m.courses.c.id.label("course_id"),
                m.courses.c.name.label("course"),
                m.courses.c.code.label("course_code"),
                term_column.label("term"),
                m.grade_archives.c.score.label("archive_score")
                if source == "RETAKE"
                else literal(None, type_=m.grade_archives.c.score.type).label("archive_score"),
            ).select_from(joins)
            if department_id is not None:
                query = query.where(student.c.department_id == department_id)
            if course_id is not None:
                query = query.where(m.courses.c.id == course_id)
            if term is not None:
                query = query.where(term_column == term)
            if created_from:
                query = query.where(table.c.created_at >= created_from)
            if created_to:
                query = query.where(table.c.created_at < created_to)
            queries.append(query)
        # One statement gives both sources a consistent statement snapshot in MySQL.
        facts = list(connection.execute(queries[0].union_all(queries[1]).limit(10001)).mappings())
        if len(facts) > 10000:
            raise invalid("结果超过演示统计容量，请缩小院系、课程、学期或申请时间范围")
        grouped = {}
        for item in facts:
            key = (
                item["department_id"]
                if dimension == "department"
                else item["course_id"]
                if dimension == "course"
                else item["term"]
            )
            grouped.setdefault(key, []).append(item)
        groups = []
        for key, items in grouped.items():
            label = (
                items[0]["department"]
                if dimension == "department"
                else f"{items[0]['course_code']} · {items[0]['course']}"
                if dimension == "course"
                else items[0]["term"]
            )
            groups.append({"key": str(key), "label": label, **metrics(items)})
        groups.sort(key=lambda r: r["label"])
        bands = [
            {
                "label": label,
                "count": sum(
                    r["archive_score"] is not None and low <= r["archive_score"] < high
                    for r in facts
                    if r["source"] == "RETAKE"
                ),
            }
            for label, low, high in [
                ("0–59.99", 0, 60),
                ("60–69.99", 60, 70),
                ("70–79.99", 70, 80),
                ("80–89.99", 80, 90),
                ("90–100", 90, 101),
            ]
        ]
        total = metrics(facts)
        scope = (
            actor.department_name
            if actor.role == Role.DEPARTMENT_ADMIN
            else "全校"
            if department_id is None
            else connection.scalar(
                select(m.departments.c.name).where(m.departments.c.id == department_id)
            )
            or "指定院系"
        )
        return {
            "scope": scope,
            "dimension": dimension,
            "filters": {
                "departmentId": department_id,
                "courseId": course_id,
                "term": term,
                "createdFrom": created_from,
                "createdTo": created_to,
            },
            "generatedAt": utcnow(),
            "total": total,
            "groups": groups,
            "scoreBands": bands,
            "basis": [
                "按申请提交时间筛选队列，左闭右开；无时间筛选时为全部申请。",
                "按申请记录计数，驳回后重提分别计数；不等同于去重学生人数。",
                "已选课包含待录分、待归档和已归档；缓考通过包含已安排。",
                "分数仅取该队列当前已归档的重修成绩；通过率分母为归档成绩数，及格线60分。",
                "未归档成绩不计入均分或通过率；无归档样本时返回空值，零分保留。",
            ],
            "summary": f"{scope}范围内共{total['deferrals']}份缓考申请、{total['retakes']}份重修申请，待审核{total['pendingReview']}份。已有{total['archived']}份重修成绩归档，及格{total['passed']}份。",
        }


def safe_cell(value):
    if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + value
    return value


def export_csv(data):
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    keys = [
        "deferrals",
        "deferralsApproved",
        "retakes",
        "pendingReview",
        "rejected",
        "retakesEnrolled",
        "archived",
        "passed",
        "passRate",
        "averageScore",
    ]
    writer.writerow(
        [
            "范围",
            "分组",
            "缓考申请数",
            "缓考通过数",
            "重修申请数",
            "待审核数",
            "驳回数",
            "已选课数",
            "归档数",
            "归档及格数",
            "归档通过率(%)，分母=归档数",
            "归档均分",
        ]
    )
    for row in [{"label": "合计", **data["total"]}, *data["groups"]]:
        writer.writerow(
            [
                safe_cell(data["scope"]),
                safe_cell(row["label"]),
                *[row[k] if row[k] is not None else "" for k in keys],
            ]
        )
    return "\ufeff" + output.getvalue()
