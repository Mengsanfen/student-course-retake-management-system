from datetime import UTC, timedelta, timezone

from sqlalchemy import or_, select, update

from app import models as m
from app import outcome_repository as repo
from app import repository as dr
from app import retake_repository as rr
from app.database import transaction
from app.errors import conflict, forbidden, invalid
from app.schemas import Role
from app.security import utcnow
from app.validation_audit import audited, reject_if


def require_text(value, label):
    if reject_if("require_text: len(value.strip()) < 2", (len(value.strip()) < 2)):
        raise invalid(f"{label}至少填写2字有效内容")
    return value.strip()


def intervals_overlap(start, end, other_start, other_end):
    # Half-open intervals: an exam can begin exactly when the preceding one ends.
    return start < other_end and other_start < end


@audited("outcome_service.arrange")
def arrange(engine, actor, application_id, body):
    if reject_if("arrange: actor.role != Role.SCHOOL_ADMIN", (actor.role != Role.SCHOOL_ADMIN)):
        raise forbidden()
    reason = require_text(body.reason, "安排或调整说明")
    room = body.room.strip().upper()
    if reject_if("arrange: not room", (not room)):
        raise invalid("教室不能为空")
    start = body.starts_at.astimezone(UTC)
    end = start + timedelta(minutes=body.duration_minutes)
    with transaction(engine, write=True) as connection:
        # All scheduling writers share the same ordered locks, including when no exam exists yet.
        connection.execute(
            select(m.users.c.id)
            .where(m.users.c.role == Role.SCHOOL_ADMIN)
            .order_by(m.users.c.id)
            .with_for_update()
        ).all()
        row = dr.get_application(connection, actor, application_id)
        connection.execute(
            select(m.applications.c.id)
            .where(m.applications.c.id == application_id)
            .with_for_update()
        ).one()
        row = dr.get_application(connection, actor, application_id)
        detail = repo.exam_detail(connection, actor, application_id)
        current = detail.arrangement
        if reject_if(
            "arrange: body.expected_version != (current.version if current else 0)",
            (body.expected_version != (current.version if current else 0)),
        ):
            raise conflict("考试安排已更新，请刷新后重试")
        now = utcnow()
        if reject_if("arrange: start <= now", (start <= now)):
            raise invalid("缓考时间必须晚于当前时间")
        if reject_if(
            "arrange: start < detail.original_exam_at + timedelta(minutes=120)",
            (start < detail.original_exam_at + timedelta(minutes=120)),
        ):
            raise invalid("缓考须安排在原考试结束后（原考试演示时长120分钟）")
        if reject_if(
            "arrange: current and current.starts_at <= now", (current and current.starts_at <= now)
        ):
            raise conflict("考试已开始，不能再调整安排")
        if reject_if(
            "arrange: current and (start, end, room) == (current.starts_at, current.ends_at, current.room)",
            (current and (start, end, room) == (current.starts_at, current.ends_at, current.room)),
        ):
            raise conflict("考试安排没有变化")
        if reject_if(
            'arrange: row["status"] not in ("APPROVED", "SCHEDULED")',
            (row["status"] not in ("APPROVED", "SCHEDULED")),
        ):
            raise conflict("仅审核通过的申请可安排缓考")
        # Existing dated deferral exams: student, teacher and room occupancy.
        existing = connection.execute(
            select(m.exam_arrangements, m.enrollments.c.student_id, m.offerings.c.teacher_id)
            .select_from(
                m.exam_arrangements.join(m.applications).join(m.enrollments).join(m.offerings)
            )
            .where(
                m.exam_arrangements.c.application_id != application_id,
                m.exam_arrangements.c.starts_at < end,
                m.exam_arrangements.c.ends_at > start,
            )
        ).mappings()
        for exam in existing:
            labels = []
            if exam["student_id"] == row["student_id"]:
                labels.append("学生")
            if exam["teacher_id"] == row["teacher_id"]:
                labels.append("任课教师")
            if exam["room"].upper() == room:
                labels.append("教室")
            if reject_if("arrange: labels", (labels)):
                raise conflict(
                    f"{'、'.join(labels)}与缓考申请 #{exam['application_id']} 的考试安排冲突"
                )
        regular = connection.execute(
            select(m.offerings.c.id, m.offerings.c.exam_at, m.courses.c.name)
            .select_from(m.offerings.join(m.enrollments).join(m.courses))
            .where(
                m.enrollments.c.score.is_(None),
                or_(
                    m.enrollments.c.student_id == row["student_id"],
                    m.offerings.c.teacher_id == row["teacher_id"],
                ),
            )
        ).all()
        for exam in regular:
            if reject_if(
                "arrange: intervals_overlap(start, end, exam.exam_at, exam.exam_at + timedelta(minutes=120))",
                (
                    intervals_overlap(
                        start, end, exam.exam_at, exam.exam_at + timedelta(minutes=120)
                    )
                ),
            ):
                raise conflict(f"学生或任课教师与《{exam.name}》的原考试时间冲突")
        version = body.expected_version + 1
        values = dict(
            starts_at=start,
            ends_at=end,
            room=room,
            version=version,
            updated_by=actor.id,
            updated_at=now,
        )
        if current:
            arrangement_id = current.id
            connection.execute(
                update(m.exam_arrangements)
                .where(m.exam_arrangements.c.id == current.id)
                .values(**values)
            )
        else:
            arrangement_id = connection.execute(
                m.exam_arrangements.insert().values(application_id=application_id, **values)
            ).inserted_primary_key[0]
        connection.execute(
            m.exam_revisions.insert().values(
                arrangement_id=arrangement_id,
                version=version,
                starts_at=start,
                ends_at=end,
                room=room,
                reason=reason,
                operator_id=actor.id,
                created_at=now,
            )
        )
        connection.execute(
            update(m.applications)
            .where(m.applications.c.id == application_id)
            .values(status="SCHEDULED", updated_at=now)
        )
        display = start.astimezone(timezone(timedelta(hours=8))).strftime("%Y-%m-%d %H:%M")
        for recipient in {row["student_id"], row["teacher_id"]}:
            dr.notify(
                connection,
                recipient,
                "缓考安排已发布" if version == 1 else "缓考安排已调整",
                f"{row['course_name']}：北京时间{display}，{room}，{body.duration_minutes}分钟。请查看最新安排。",
                application_id,
                now,
            )
        return repo.exam_detail(connection, actor, application_id)


def lock_result(connection, actor, application_id):
    initial = rr.get_application(connection, actor, application_id)
    if reject_if('lock_result: initial["class_id"] is None', (initial["class_id"] is None)):
        raise conflict("重修申请尚未完成选课")
    # Same class lock used by enrollment; then application, then its unique grade.
    connection.execute(
        select(m.retake_classes.c.id)
        .where(m.retake_classes.c.id == initial["class_id"])
        .with_for_update()
    ).one()
    connection.execute(
        select(m.retakes.c.id).where(m.retakes.c.id == application_id).with_for_update()
    ).one()
    row = rr.get_application(connection, actor, application_id)
    enrollment_id = connection.scalar(
        select(m.retake_enrollments.c.id).where(
            m.retake_enrollments.c.application_id == application_id
        )
    )
    grade = (
        connection.execute(
            select(m.retake_grades)
            .where(m.retake_grades.c.enrollment_id == enrollment_id)
            .with_for_update()
        )
        .mappings()
        .first()
    )
    return row, enrollment_id, grade


@audited("outcome_service.record_grade")
def record_grade(engine, actor, application_id, body):
    if reject_if("record_grade: actor.role != Role.TEACHER", (actor.role != Role.TEACHER)):
        raise forbidden()
    reason = require_text(body.reason, "录入或更正说明")
    with transaction(engine, write=True) as connection:
        row, enrollment_id, grade = lock_result(connection, actor, application_id)
        if reject_if(
            'record_grade: row["status"] not in ("ENROLLED", "GRADED")',
            (row["status"] not in ("ENROLLED", "GRADED")),
        ):
            raise conflict("成绩已归档并锁定，不能修改")
        if reject_if(
            'record_grade: body.expected_version != (grade["version"] if grade else 0)',
            (body.expected_version != (grade["version"] if grade else 0)),
        ):
            raise conflict("成绩版本已更新，请刷新详情后重试")
        if reject_if(
            'record_grade: grade and grade["score"] == body.score',
            (grade and grade["score"] == body.score),
        ):
            raise conflict("成绩没有变化")
        version, now = body.expected_version + 1, utcnow()
        values = dict(score=body.score, version=version, updated_by=actor.id, updated_at=now)
        if grade:
            grade_id = grade["id"]
            connection.execute(
                update(m.retake_grades).where(m.retake_grades.c.id == grade_id).values(**values)
            )
        else:
            grade_id = connection.execute(
                m.retake_grades.insert().values(enrollment_id=enrollment_id, **values)
            ).inserted_primary_key[0]
        connection.execute(
            m.grade_revisions.insert().values(
                grade_id=grade_id,
                version=version,
                old_score=grade["score"] if grade else None,
                score=body.score,
                reason=reason,
                operator_id=actor.id,
                created_at=now,
            )
        )
        connection.execute(
            update(m.retakes)
            .where(m.retakes.c.id == application_id)
            .values(status="GRADED", updated_at=now)
        )
        for recipient in connection.scalars(
            select(m.users.c.id).where(m.users.c.role == Role.SCHOOL_ADMIN)
        ):
            rr.notify(
                connection,
                recipient,
                "重修成绩待确认归档",
                f"{row['student_name']}的《{row['course_name']}》成绩已更新至v{version}，请核对后归档。",
                application_id,
                now,
                todo=True,
            )
        return repo.result_detail(connection, actor, application_id)


@audited("outcome_service.archive_grade")
def archive_grade(engine, actor, application_id, body):
    if reject_if(
        "archive_grade: actor.role != Role.SCHOOL_ADMIN", (actor.role != Role.SCHOOL_ADMIN)
    ):
        raise forbidden()
    comment = require_text(body.comment, "归档意见")
    with transaction(engine, write=True) as connection:
        row, _, grade = lock_result(connection, actor, application_id)
        if reject_if(
            'archive_grade: row["status"] != "GRADED" or grade is None',
            (row["status"] != "GRADED" or grade is None),
        ):
            raise conflict("仅教师已录入、尚未归档的成绩可确认归档")
        if reject_if(
            'archive_grade: body.expected_version != grade["version"]',
            (body.expected_version != grade["version"]),
        ):
            raise conflict("教师已更新成绩，请重新核对最新版本后归档")
        now = utcnow()
        teacher_name = connection.scalar(
            select(m.users.c.display_name).where(m.users.c.id == row["teacher_id"])
        )
        connection.execute(
            m.grade_archives.insert().values(
                grade_id=grade["id"],
                grade_version=grade["version"],
                score=grade["score"],
                original_score=row["score"],
                student_name=row["student_name"],
                student_number=row["student_number"],
                course_code=row["course_code"],
                course_name=row["course_name"],
                term=row["term"],
                class_name=row["class_name"],
                teacher_name=teacher_name,
                comment=comment,
                archived_by=actor.id,
                archived_at=now,
            )
        )
        connection.execute(
            update(m.retakes)
            .where(m.retakes.c.id == application_id)
            .values(status="ARCHIVED", updated_at=now)
        )
        for recipient in {row["student_id"], row["teacher_id"]}:
            rr.notify(
                connection,
                recipient,
                "重修成绩已归档",
                f"《{row['course_name']}》重修成绩{grade['score']}分已确认归档，可查看归档详情。",
                application_id,
                now,
            )
        return repo.result_detail(connection, actor, application_id)
