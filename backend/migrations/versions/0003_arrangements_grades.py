"""M3 exam arrangements and versioned retake grades with immutable archives."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.mysql import DATETIME

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None
ID = sa.BigInteger().with_variant(sa.Integer, "sqlite")
TIME = sa.DateTime().with_variant(DATETIME(fsp=6), "mysql")


def status_constraint(table, name, states):
    with op.batch_alter_table(table) as batch:
        batch.drop_constraint(name, type_="check")
        batch.create_check_constraint(name, "status IN (" + ",".join(repr(s) for s in states) + ")")


DEFERRAL = ["TEACHER_REVIEW", "DEPARTMENT_REVIEW", "SCHOOL_REVIEW", "APPROVED", "REJECTED"]
RETAKE = ["DEPARTMENT_REVIEW", "SCHOOL_REVIEW", "APPROVED", "REJECTED", "ENROLLED"]


def upgrade():
    status_constraint("deferral_applications", "ck_deferral_status", DEFERRAL + ["SCHEDULED"])
    status_constraint("retake_applications", "ck_retake_status", RETAKE + ["GRADED", "ARCHIVED"])
    op.create_table(
        "deferral_exam_arrangements",
        sa.Column("id", ID, primary_key=True),
        sa.Column(
            "application_id",
            ID,
            sa.ForeignKey("deferral_applications.id"),
            nullable=False,
            unique=True,
        ),
        sa.Column("starts_at", TIME, nullable=False),
        sa.Column("ends_at", TIME, nullable=False),
        sa.Column("room", sa.String(60), nullable=False),
        sa.Column("version", sa.Integer, nullable=False),
        sa.Column("updated_by", ID, sa.ForeignKey("users.id"), nullable=False),
        sa.Column("updated_at", TIME, nullable=False),
        sa.CheckConstraint("ends_at>starts_at AND version>=1", name="ck_exam_arrangement"),
        sa.Index("idx_exam_interval", "starts_at", "ends_at"),
    )
    op.create_table(
        "deferral_exam_revisions",
        sa.Column("id", ID, primary_key=True),
        sa.Column(
            "arrangement_id", ID, sa.ForeignKey("deferral_exam_arrangements.id"), nullable=False
        ),
        sa.Column("version", sa.Integer, nullable=False),
        sa.Column("starts_at", TIME, nullable=False),
        sa.Column("ends_at", TIME, nullable=False),
        sa.Column("room", sa.String(60), nullable=False),
        sa.Column("reason", sa.String(500), nullable=False),
        sa.Column("operator_id", ID, sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", TIME, nullable=False),
        sa.UniqueConstraint("arrangement_id", "version", name="uq_exam_revision"),
    )
    op.create_table(
        "retake_grades",
        sa.Column("id", ID, primary_key=True),
        sa.Column(
            "enrollment_id", ID, sa.ForeignKey("retake_enrollments.id"), nullable=False, unique=True
        ),
        sa.Column("score", sa.Numeric(5, 2), nullable=False),
        sa.Column("version", sa.Integer, nullable=False),
        sa.Column("updated_by", ID, sa.ForeignKey("users.id"), nullable=False),
        sa.Column("updated_at", TIME, nullable=False),
        sa.CheckConstraint("score BETWEEN 0 AND 100 AND version>=1", name="ck_retake_grade"),
    )
    op.create_table(
        "retake_grade_revisions",
        sa.Column("id", ID, primary_key=True),
        sa.Column("grade_id", ID, sa.ForeignKey("retake_grades.id"), nullable=False),
        sa.Column("version", sa.Integer, nullable=False),
        sa.Column("old_score", sa.Numeric(5, 2)),
        sa.Column("score", sa.Numeric(5, 2), nullable=False),
        sa.Column("reason", sa.String(500), nullable=False),
        sa.Column("operator_id", ID, sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", TIME, nullable=False),
        sa.UniqueConstraint("grade_id", "version", name="uq_grade_revision"),
        sa.CheckConstraint(
            "score BETWEEN 0 AND 100 AND (old_score IS NULL OR old_score BETWEEN 0 AND 100)",
            name="ck_grade_revision_score",
        ),
    )
    op.create_table(
        "retake_grade_archives",
        sa.Column("id", ID, primary_key=True),
        sa.Column("grade_id", ID, sa.ForeignKey("retake_grades.id"), nullable=False, unique=True),
        sa.Column("grade_version", sa.Integer, nullable=False),
        sa.Column("score", sa.Numeric(5, 2), nullable=False),
        sa.Column("original_score", sa.Numeric(5, 2), nullable=False),
        sa.Column("student_name", sa.String(50), nullable=False),
        sa.Column("student_number", sa.String(50), nullable=False),
        sa.Column("course_code", sa.String(30), nullable=False),
        sa.Column("course_name", sa.String(100), nullable=False),
        sa.Column("term", sa.String(60), nullable=False),
        sa.Column("class_name", sa.String(80), nullable=False),
        sa.Column("teacher_name", sa.String(50), nullable=False),
        sa.Column("comment", sa.String(500), nullable=False),
        sa.Column("archived_by", ID, sa.ForeignKey("users.id"), nullable=False),
        sa.Column("archived_at", TIME, nullable=False),
        sa.CheckConstraint(
            "score BETWEEN 0 AND 100 AND original_score BETWEEN 0 AND 100 AND grade_version>=1",
            name="ck_archive_score",
        ),
    )


def downgrade():
    # Do not silently discard academic evidence or rewind completed workflows.
    bind = op.get_bind()
    for name in ("deferral_exam_arrangements", "retake_grades"):
        if bind.scalar(sa.text("SELECT COUNT(*) FROM " + name)):
            raise RuntimeError("M3 contains academic evidence; restore a verified backup instead.")
    for name in (
        "retake_grade_archives",
        "retake_grade_revisions",
        "retake_grades",
        "deferral_exam_revisions",
        "deferral_exam_arrangements",
    ):
        op.drop_table(name)
    status_constraint("retake_applications", "ck_retake_status", RETAKE)
    status_constraint("deferral_applications", "ck_deferral_status", DEFERRAL)
