from sqlalchemy import func, select

from app import models as m
from app import repository as dr
from app import retake_repository as rr
from app.errors import conflict
from app.outcome_schemas import (
    Arrangement,
    ArrangementRevision,
    ExamDetail,
    GradeArchive,
    GradeRevision,
    ResultDetail,
)
from app.retake_schemas import RetakeApplication
from app.schemas import Application, Page, Role


def exam_detail(connection, actor, application_id):
    row = dr.get_application(connection, actor, application_id)
    if row["status"] not in ("APPROVED", "SCHEDULED"):
        raise conflict("仅审核通过的缓考申请可安排考试")
    current = (
        connection.execute(
            select(m.exam_arrangements, m.users.c.display_name.label("operator_name"))
            .join(m.users, m.users.c.id == m.exam_arrangements.c.updated_by)
            .where(m.exam_arrangements.c.application_id == application_id)
        )
        .mappings()
        .first()
    )
    revisions = []
    if current:
        revisions = [
            ArrangementRevision.model_validate(item)
            for item in connection.execute(
                select(m.exam_revisions, m.users.c.display_name.label("operator_name"))
                .join(m.users, m.users.c.id == m.exam_revisions.c.operator_id)
                .where(m.exam_revisions.c.arrangement_id == current["id"])
                .order_by(m.exam_revisions.c.version.desc())
            ).mappings()
        ]
    teacher_name, original_exam_at = connection.execute(
        select(m.users.c.display_name, m.offerings.c.exam_at)
        .select_from(
            m.enrollments.join(m.offerings).join(m.users, m.users.c.id == m.offerings.c.teacher_id)
        )
        .where(m.enrollments.c.id == row["enrollment_id"])
    ).one()
    return ExamDetail(
        application=Application.model_validate(row),
        teacher_name=teacher_name,
        original_exam_at=original_exam_at,
        arrangement=Arrangement.model_validate(current) if current else None,
        revisions=revisions,
    )


def list_exams(connection, actor, page, size, status):
    condition = dr.scope(actor) & m.applications.c.status.in_(["APPROVED", "SCHEDULED"])
    if status:
        condition &= m.applications.c.status == status
    total = connection.scalar(
        select(func.count()).select_from(dr.application_from).where(condition)
    )
    ids = connection.scalars(
        select(m.applications.c.id)
        .select_from(dr.application_from)
        .where(condition)
        .order_by(m.applications.c.updated_at.desc(), m.applications.c.id.desc())
        .limit(size)
        .offset((page - 1) * size)
    )
    return Page[ExamDetail](
        items=[exam_detail(connection, actor, aid) for aid in ids],
        page=page,
        size=size,
        total=total,
    )


def result_detail(connection, actor, application_id):
    row = rr.get_application(connection, actor, application_id)
    if row["status"] not in ("ENROLLED", "GRADED", "ARCHIVED"):
        raise conflict("重修申请须完成选课后才能办理成绩")
    teacher_name = connection.scalar(
        select(m.users.c.display_name).where(m.users.c.id == row["teacher_id"])
    )
    grade = (
        connection.execute(
            select(m.retake_grades, m.users.c.display_name.label("operator_name"))
            .join(
                m.retake_enrollments, m.retake_enrollments.c.id == m.retake_grades.c.enrollment_id
            )
            .join(m.users, m.users.c.id == m.retake_grades.c.updated_by)
            .where(m.retake_enrollments.c.application_id == application_id)
        )
        .mappings()
        .first()
    )
    archive, revisions = None, []
    visible = actor.role != Role.STUDENT or row["status"] == "ARCHIVED"
    if grade and visible:
        revisions = [
            GradeRevision.model_validate(item)
            for item in connection.execute(
                select(m.grade_revisions, m.users.c.display_name.label("operator_name"))
                .join(m.users, m.users.c.id == m.grade_revisions.c.operator_id)
                .where(m.grade_revisions.c.grade_id == grade["id"])
                .order_by(m.grade_revisions.c.version.desc())
            ).mappings()
        ]
        archive_row = (
            connection.execute(
                select(m.grade_archives, m.users.c.display_name.label("archiver_name"))
                .join(m.users, m.users.c.id == m.grade_archives.c.archived_by)
                .where(m.grade_archives.c.grade_id == grade["id"])
            )
            .mappings()
            .first()
        )
        archive = GradeArchive.model_validate(archive_row) if archive_row else None
    return ResultDetail(
        application=RetakeApplication.model_validate(row),
        teacher_name=teacher_name,
        score=grade["score"] if grade and visible else None,
        version=grade["version"] if grade and visible else 0,
        updated_at=grade["updated_at"] if grade and visible else None,
        operator_name=grade["operator_name"] if grade and visible else None,
        revisions=revisions,
        archive=archive,
    )


def list_results(connection, actor, page, size, status, class_id):
    condition = rr.scope(actor) & m.retakes.c.status.in_(["ENROLLED", "GRADED", "ARCHIVED"])
    if status:
        condition &= m.retakes.c.status == status
    if class_id:
        condition &= m.retake_classes.c.id == class_id
    total = connection.scalar(
        select(func.count()).select_from(rr.application_from).where(condition)
    )
    ids = connection.scalars(
        select(m.retakes.c.id)
        .select_from(rr.application_from)
        .where(condition)
        .order_by(m.retakes.c.updated_at.desc(), m.retakes.c.id.desc())
        .limit(size)
        .offset((page - 1) * size)
    )
    return Page[ResultDetail](
        items=[result_detail(connection, actor, aid) for aid in ids],
        page=page,
        size=size,
        total=total,
    )
