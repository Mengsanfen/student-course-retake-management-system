"""Scoped individual lists and original-enrollment cohort rates, from single SQL snapshots."""

from sqlalchemy import exists, literal, select

from app import models as m
from app import repository as dr
from app import retake_repository as rr
from app.database import transaction
from app.errors import invalid
from app.security import utcnow
from app.statistics_service import check_scope

HIGH_RETAKE_PERCENT = 30
MIN_COURSE_UNITS = 5

STATUSES = {
    "TEACHER_REVIEW",
    "DEPARTMENT_REVIEW",
    "SCHOOL_REVIEW",
    "APPROVED",
    "REJECTED",
    "SCHEDULED",
    "ENROLLED",
    "GRADED",
    "ARCHIVED",
}


def roster(
    engine,
    actor,
    *,
    department_id=None,
    course_id=None,
    term=None,
    created_from=None,
    created_to=None,
    source=None,
    status=None,
    class_id=None,
    class_name=None,
    student_number=None,
):
    department_id = check_scope(actor, department_id)
    class_name = (class_name or "").strip() or None
    student_number = (student_number or "").strip() or None
    if source not in (None, "DEFERRAL", "RETAKE") or (
        status is not None and status not in STATUSES
    ):
        raise invalid("名单类别或状态不存在")
    if created_from and created_to and created_from >= created_to:
        raise invalid("结束时间必须晚于开始时间")
    queries = []
    original = m.offerings.alias("original_offering")
    teacher = m.users.alias("roster_teacher")
    for kind, table, student, joins, term_column in (
        (
            "DEFERRAL",
            m.applications,
            dr.student,
            dr.application_from.outerjoin(
                m.exam_arrangements, m.exam_arrangements.c.application_id == m.applications.c.id
            ).join(teacher, teacher.c.id == m.offerings.c.teacher_id),
            m.offerings.c.term,
        ),
        (
            "RETAKE",
            m.retakes,
            rr.student,
            rr.application_from.join(original, original.c.id == m.enrollments.c.offering_id)
            .outerjoin(teacher, teacher.c.id == m.retake_classes.c.teacher_id)
            .outerjoin(
                m.retake_grades, m.retake_grades.c.enrollment_id == m.retake_enrollments.c.id
            )
            .outerjoin(m.grade_archives, m.grade_archives.c.grade_id == m.retake_grades.c.id),
            m.academic_terms.c.name,
        ),
    ):
        is_retake = kind == "RETAKE"
        query = select(
            literal(kind).label("source"),
            table.c.id,
            table.c.status,
            student.c.username.label("studentNumber"),
            student.c.display_name.label("studentName"),
            m.departments.c.name.label("department"),
            m.courses.c.code.label("courseCode"),
            m.courses.c.name.label("course"),
            (original.c.term if is_retake else m.offerings.c.term).label("originalTerm"),
            term_column.label("term"),
            teacher.c.display_name.label("teacherName"),
            (m.retake_classes.c.name if is_retake else literal(None)).label("className"),
            (
                m.retake_enrollments.c.created_at
                if is_retake
                else literal(None, type_=m.retake_enrollments.c.created_at.type)
            ).label("enrolledAt"),
            (
                m.grade_archives.c.score
                if is_retake
                else literal(None, type_=m.grade_archives.c.score.type)
            ).label("archivedScore"),
            (
                literal(None, type_=m.exam_arrangements.c.starts_at.type)
                if is_retake
                else m.exam_arrangements.c.starts_at
            ).label("examStartsAt"),
            (literal(None) if is_retake else m.exam_arrangements.c.room).label("examRoom"),
            table.c.created_at.label("createdAt"),
        ).select_from(joins)
        if source is not None:
            query = query.where(literal(kind) == source)
        if status is not None:
            query = query.where(table.c.status == status)
        if department_id is not None:
            query = query.where(student.c.department_id == department_id)
        if course_id is not None:
            query = query.where(m.courses.c.id == course_id)
        if term is not None:
            query = query.where(term_column == term)
        if class_id is not None:
            query = (
                query.where(m.retake_classes.c.id == class_id)
                if is_retake
                else query.where(literal(False))
            )
        if class_name is not None:
            query = query.where(
                m.retake_classes.c.name.icontains(class_name, autoescape=True)
                if is_retake
                else literal(False)
            )
        if student_number is not None:
            query = query.where(student.c.username == student_number)
        if created_from:
            query = query.where(table.c.created_at >= created_from)
        if created_to:
            query = query.where(table.c.created_at < created_to)
        queries.append(query)
    with transaction(engine) as connection:
        combined = queries[0].union_all(queries[1]).subquery()
        rows = list(
            connection.execute(
                select(combined).order_by(combined.c.source, combined.c.id).limit(10001)
            ).mappings()
        )
        if len(rows) > 10000:
            raise invalid("名单超过10000条，请缩小筛选范围后导出")
        return {
            "items": [
                {
                    **r,
                    "archivedScore": float(r["archivedScore"])
                    if r["archivedScore"] is not None
                    else None,
                }
                for r in rows
            ],
            "total": len(rows),
            "generatedAt": utcnow(),
            "scope": actor.department_name
            if actor.role == "DEPARTMENT_ADMIN"
            else "全校"
            if department_id is None
            else f"院系ID {department_id}",
            "filters": dict(
                departmentId=department_id,
                courseId=course_id,
                term=term,
                source=source,
                status=status,
                classId=class_id,
                className=class_name,
                studentNumber=student_number,
                createdFrom=created_from,
                createdTo=created_to,
            ),
            "basis": [
                "每行一份申请，驳回重提分别保留；学期为缓考原学期或重修目标学期，原修读学期单独列出。",
                "班级名称按关键词匹配，仅返回对应班级的已选课申请；学号按完整文本匹配，仅显示已归档成绩。",
                "不含证明材料、申请理由和审核意见；仅校教务及本院系教务可查看。",
                "提交时间区间左闭右开；UTC时间使用含偏移ISO格式；导出时重新查询形成静态快照。",
            ],
        }


def rates(
    engine, actor, *, department_id=None, course_id=None, original_term=None, dimension="department"
):
    department_id = check_scope(actor, department_id)
    if dimension not in ("department", "course", "term"):
        raise invalid("统计维度不存在")
    approved_deferral = exists(
        select(m.applications.c.id).where(
            m.applications.c.enrollment_id == m.enrollments.c.id,
            m.applications.c.status.in_(["APPROVED", "SCHEDULED"]),
        )
    )
    approved_retake = exists(
        select(m.retakes.c.id).where(
            m.retakes.c.enrollment_id == m.enrollments.c.id,
            m.retakes.c.status.in_(["APPROVED", "ENROLLED", "GRADED", "ARCHIVED"]),
        )
    )
    query = select(
        m.enrollments.c.student_id,
        m.offerings.c.course_id,
        m.offerings.c.term,
        m.users.c.department_id,
        m.departments.c.name.label("department"),
        m.courses.c.name.label("course"),
        m.courses.c.code.label("course_code"),
        approved_deferral.label("deferral"),
        approved_retake.label("retake"),
    ).select_from(
        m.enrollments.join(m.offerings)
        .join(m.courses)
        .join(m.users, m.users.c.id == m.enrollments.c.student_id)
        .join(m.departments)
    )
    if department_id is not None:
        query = query.where(m.users.c.department_id == department_id)
    if course_id is not None:
        query = query.where(m.courses.c.id == course_id)
    if original_term is not None:
        query = query.where(m.offerings.c.term == original_term)
    with transaction(engine) as connection:
        rows = list(connection.execute(query.limit(10001)).mappings())
    if len(rows) > 10000:
        raise invalid("修读记录超过10000条，请缩小院系、课程或原修读学期范围")
    units = {}
    for row in rows:
        key = row["student_id"], row["course_id"], row["term"]
        if key not in units:
            units[key] = dict(row)
        else:
            units[key]["deferral"] |= row["deferral"]
            units[key]["retake"] |= row["retake"]

    def aggregate(items):
        n = len(items)
        d = sum(bool(r["deferral"]) for r in items)
        t = sum(bool(r["retake"]) for r in items)
        return dict(
            populationUnits=n,
            uniqueStudents=len({r["student_id"] for r in items}),
            deferralUnits=d,
            retakeUnits=t,
            deferralRate=round(100 * d / n, 2) if n else None,
            retakeRate=round(100 * t / n, 2) if n else None,
        )

    groups = {}
    courses = {}
    for row in units.values():
        courses.setdefault(row["course_id"], []).append(row)
        key = (
            row["department_id"]
            if dimension == "department"
            else row["course_id"]
            if dimension == "course"
            else row["term"]
        )
        groups.setdefault(key, []).append(row)
    course_flags = []
    for key, items in courses.items():
        values = aggregate(items)
        sample = values["populationUnits"]
        # Compare counts directly so display rounding cannot change the flag.
        flag = (
            "LOW_SAMPLE"
            if sample < MIN_COURSE_UNITS
            else "HIGH"
            if 100 * values["retakeUnits"] >= HIGH_RETAKE_PERCENT * sample
            else "NORMAL"
        )
        course_flags.append(
            dict(
                key=str(key),
                label=f"{items[0]['course_code']} · {items[0]['course']}",
                flag=flag,
                **values,
            )
        )
    course_flags.sort(
        key=lambda row: (
            {"HIGH": 0, "NORMAL": 1, "LOW_SAMPLE": 2}[row["flag"]],
            -row["retakeRate"],
            -row["retakeUnits"],
            row["label"],
        )
    )
    return dict(
        scope=actor.department_name
        if actor.role == "DEPARTMENT_ADMIN"
        else "全校"
        if department_id is None
        else f"院系ID {department_id}",
        dimension=dimension,
        generatedAt=utcnow(),
        filters=dict(departmentId=department_id, courseId=course_id, originalTerm=original_term),
        total=aggregate(list(units.values())),
        retakeFlagRule=dict(thresholdPercent=HIGH_RETAKE_PERCENT, minimumUnits=MIN_COURSE_UNITS),
        courseFlags=course_flags,
        groups=sorted(
            [
                dict(
                    key=str(key),
                    label=items[0]["department"]
                    if dimension == "department"
                    else f"{items[0]['course_code']} · {items[0]['course']}"
                    if dimension == "course"
                    else items[0]["term"],
                    **aggregate(items),
                )
                for key, items in groups.items()
            ],
            key=lambda r: r["label"],
        ),
        basis=[
            "分母为原修读记录按学生＋课程＋原修读学期去重后的修读单元数，含未申请者及已停用历史账号、课程。",
            "缓考分子为至少一份APPROVED/SCHEDULED申请的修读单元；重修分子为至少一份APPROVED/ENROLLED/GRADED/ARCHIVED申请的修读单元。",
            "缓考率/重修率=对应办理通过修读单元数÷全部修读单元数；重复开课和跨目标学期重修合并，同一单元可同时计入两种分子。",
            "学期按原修读学期筛选，不采用重修目标学期；按当前办理结果回看原修读队列，不设申请日期筛选，不表示同期新增发生率。",
            "无分母时率为空；人数与修读单元不同，跨课程分组的去重人数不可相加。",
            f"答辩演示标记：同一筛选范围内，课程至少有{MIN_COURSE_UNITS}个原修读单元且重修率达到{HIGH_RETAKE_PERCENT}%时标记为高重修率；不足{MIN_COURSE_UNITS}个仅标记样本不足。",
        ],
    )
