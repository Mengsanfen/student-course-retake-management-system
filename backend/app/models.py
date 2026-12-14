from datetime import UTC

import sqlalchemy as sa
from sqlalchemy.dialects.mysql import DATETIME
from sqlalchemy.types import TypeDecorator

metadata = sa.MetaData()
ID = sa.BigInteger().with_variant(sa.Integer, "sqlite")


class UTCDateTime(TypeDecorator):
    """Persist naive UTC, expose aware UTC, including when the DB has no TZ type."""

    impl = sa.DateTime
    cache_ok = True

    def load_dialect_impl(self, dialect):
        return dialect.type_descriptor(
            DATETIME(fsp=6) if dialect.name == "mysql" else sa.DateTime()
        )

    def process_bind_param(self, value, dialect):
        if value is None:
            return None
        if value.tzinfo is None:
            raise ValueError("Timezone-aware datetime required")
        return value.astimezone(UTC).replace(tzinfo=None)

    def process_result_value(self, value, dialect):
        return value.replace(tzinfo=UTC) if value is not None else None


departments = sa.Table(
    "departments",
    metadata,
    sa.Column("id", ID, primary_key=True, autoincrement=False),
    sa.Column("name", sa.String(100), nullable=False, unique=True),
)
users = sa.Table(
    "users",
    metadata,
    sa.Column("id", ID, primary_key=True, autoincrement=False),
    sa.Column("username", sa.String(50), nullable=False, unique=True),
    sa.Column("password_hash", sa.String(100), nullable=False),
    sa.Column("display_name", sa.String(50), nullable=False),
    sa.Column("role", sa.String(30), nullable=False),
    sa.Column("department_id", ID, sa.ForeignKey("departments.id"), nullable=False),
    sa.CheckConstraint(
        "role IN ('STUDENT','TEACHER','DEPARTMENT_ADMIN','SCHOOL_ADMIN')", name="ck_user_role"
    ),
)
courses = sa.Table(
    "courses",
    metadata,
    sa.Column("id", ID, primary_key=True, autoincrement=False),
    sa.Column("code", sa.String(30), nullable=False, unique=True),
    sa.Column("name", sa.String(100), nullable=False),
    sa.Column("credits", sa.Numeric(3, 1), nullable=False),
)
offerings = sa.Table(
    "course_offerings",
    metadata,
    sa.Column("id", ID, primary_key=True, autoincrement=False),
    sa.Column("course_id", ID, sa.ForeignKey("courses.id"), nullable=False),
    sa.Column("teacher_id", ID, sa.ForeignKey("users.id"), nullable=False),
    sa.Column("term", sa.String(30), nullable=False),
    sa.Column("exam_at", UTCDateTime(), nullable=False),
)
enrollments = sa.Table(
    "enrollments",
    metadata,
    sa.Column("id", ID, primary_key=True, autoincrement=False),
    sa.Column("student_id", ID, sa.ForeignKey("users.id"), nullable=False),
    sa.Column("offering_id", ID, sa.ForeignKey("course_offerings.id"), nullable=False),
    sa.Column("score", sa.Numeric(5, 2)),
    sa.UniqueConstraint("student_id", "offering_id", name="uq_enrollment"),
    sa.CheckConstraint("score IS NULL OR (score>=0 AND score<=100)", name="ck_score"),
)
attachments = sa.Table(
    "attachments",
    metadata,
    sa.Column("id", ID, primary_key=True),
    sa.Column("owner_id", ID, sa.ForeignKey("users.id"), nullable=False),
    sa.Column("storage_name", sa.String(80), nullable=False, unique=True),
    sa.Column("original_name", sa.String(180), nullable=False),
    sa.Column("media_type", sa.String(50), nullable=False),
    sa.Column("size_bytes", sa.BigInteger, nullable=False),
    sa.Column("created_at", UTCDateTime(), nullable=False),
)
applications = sa.Table(
    "deferral_applications",
    metadata,
    sa.Column("id", ID, primary_key=True),
    sa.Column("enrollment_id", ID, sa.ForeignKey("enrollments.id"), nullable=False),
    sa.Column("attachment_id", ID, sa.ForeignKey("attachments.id"), nullable=False, unique=True),
    sa.Column("reason", sa.String(1000), nullable=False),
    sa.Column("status", sa.String(30), nullable=False),
    sa.Column("created_at", UTCDateTime(), nullable=False),
    sa.Column("updated_at", UTCDateTime(), nullable=False),
    sa.CheckConstraint(
        "status IN ('TEACHER_REVIEW','DEPARTMENT_REVIEW','SCHOOL_REVIEW','APPROVED','REJECTED','SCHEDULED')",
        name="ck_deferral_status",
    ),
    sa.Index("idx_deferral_enrollment", "enrollment_id", "status"),
    sa.Index("idx_deferral_status", "status", "created_at"),
)
approvals = sa.Table(
    "approval_records",
    metadata,
    sa.Column("id", ID, primary_key=True),
    sa.Column("application_id", ID, sa.ForeignKey("deferral_applications.id"), nullable=False),
    sa.Column("reviewer_id", ID, sa.ForeignKey("users.id"), nullable=False),
    sa.Column("stage", sa.String(30), nullable=False),
    sa.Column("decision", sa.String(10), nullable=False),
    sa.Column("comment", sa.String(500), nullable=False),
    sa.Column("created_at", UTCDateTime(), nullable=False),
    sa.UniqueConstraint("application_id", "stage", name="uq_approval_stage"),
    sa.CheckConstraint("decision IN ('APPROVE','REJECT')", name="ck_decision"),
)
notifications = sa.Table(
    "notifications",
    metadata,
    sa.Column("id", ID, primary_key=True),
    sa.Column("recipient_id", ID, sa.ForeignKey("users.id"), nullable=False),
    sa.Column("title", sa.String(100), nullable=False),
    sa.Column("content", sa.String(500), nullable=False),
    sa.Column("application_id", ID, sa.ForeignKey("deferral_applications.id")),
    sa.Column("is_read", sa.Boolean, nullable=False, server_default=sa.false()),
    sa.Column("created_at", UTCDateTime(), nullable=False),
    sa.Index("idx_notification_recipient", "recipient_id", "created_at"),
)
sessions = sa.Table(
    "auth_sessions",
    metadata,
    sa.Column("token_hash", sa.String(64), primary_key=True),
    sa.Column("user_id", ID, sa.ForeignKey("users.id")),
    sa.Column("csrf_token", sa.String(64), nullable=False),
    sa.Column("expires_at", UTCDateTime(), nullable=False, index=True),
)

academic_terms = sa.Table(
    "academic_terms",
    metadata,
    sa.Column("id", ID, primary_key=True),
    sa.Column("name", sa.String(60), nullable=False, unique=True),
    sa.Column("week_count", sa.Integer, nullable=False),
    sa.CheckConstraint("week_count BETWEEN 1 AND 30", name="ck_term_weeks"),
)

# Versioned master records retain identity and references when disabled.
for master_table in (departments, users, courses, academic_terms):
    master_table.append_column(
        sa.Column("is_enabled", sa.Boolean, nullable=False, server_default=sa.true())
    )
    master_table.append_column(sa.Column("version", sa.Integer, nullable=False, server_default="1"))

master_audits = sa.Table(
    "master_data_audits",
    metadata,
    sa.Column("id", ID, primary_key=True),
    sa.Column("resource", sa.String(20), nullable=False),
    sa.Column("record_id", ID, nullable=False),
    sa.Column("action", sa.String(20), nullable=False),
    sa.Column("before_values", sa.JSON),
    sa.Column("after_values", sa.JSON, nullable=False),
    sa.Column("reason", sa.String(500), nullable=False),
    sa.Column("operator_id", ID, sa.ForeignKey("users.id"), nullable=False),
    sa.Column("created_at", UTCDateTime(), nullable=False),
    sa.Index("idx_master_audit", "resource", "record_id", "id"),
)
offering_slots = sa.Table(
    "offering_time_slots",
    metadata,
    sa.Column("id", ID, primary_key=True),
    sa.Column("offering_id", ID, sa.ForeignKey("course_offerings.id"), nullable=False),
    sa.Column("start_week", sa.Integer, nullable=False),
    sa.Column("end_week", sa.Integer, nullable=False),
    sa.Column("weekday", sa.Integer, nullable=False),
    sa.Column("start_period", sa.Integer, nullable=False),
    sa.Column("end_period", sa.Integer, nullable=False),
    sa.Column("room", sa.String(60), nullable=False),
    sa.CheckConstraint(
        "start_week>=1 AND end_week>=start_week AND end_week<=30 AND weekday BETWEEN 1 AND 7 AND start_period>=1 AND end_period>=start_period AND end_period<=12",
        name="ck_offering_slot",
    ),
)
retakes = sa.Table(
    "retake_applications",
    metadata,
    sa.Column("id", ID, primary_key=True),
    sa.Column("student_id", ID, sa.ForeignKey("users.id"), nullable=False),
    sa.Column("enrollment_id", ID, sa.ForeignKey("enrollments.id"), nullable=False),
    sa.Column("course_id", ID, sa.ForeignKey("courses.id"), nullable=False),
    sa.Column("term_id", ID, sa.ForeignKey("academic_terms.id"), nullable=False),
    sa.Column("reason", sa.String(1000), nullable=False),
    sa.Column("status", sa.String(30), nullable=False),
    sa.Column("is_active", sa.Boolean, nullable=True),
    sa.Column("created_at", UTCDateTime(), nullable=False),
    sa.Column("updated_at", UTCDateTime(), nullable=False),
    sa.UniqueConstraint("student_id", "course_id", "term_id", "is_active", name="uq_active_retake"),
    sa.CheckConstraint(
        "status IN ('DEPARTMENT_REVIEW','SCHOOL_REVIEW','APPROVED','REJECTED','ENROLLED','GRADED','ARCHIVED')",
        name="ck_retake_status",
    ),
    sa.CheckConstraint(
        "(status='REJECTED' AND is_active IS NULL) OR (status<>'REJECTED' AND is_active IS NOT NULL AND is_active=1)",
        name="ck_retake_active",
    ),
    sa.Index("idx_retake_status", "status", "created_at"),
)
retake_approvals = sa.Table(
    "retake_approval_records",
    metadata,
    sa.Column("id", ID, primary_key=True),
    sa.Column("application_id", ID, sa.ForeignKey("retake_applications.id"), nullable=False),
    sa.Column("reviewer_id", ID, sa.ForeignKey("users.id"), nullable=False),
    sa.Column("stage", sa.String(30), nullable=False),
    sa.Column("decision", sa.String(10), nullable=False),
    sa.Column("comment", sa.String(500), nullable=False),
    sa.Column("created_at", UTCDateTime(), nullable=False),
    sa.UniqueConstraint("application_id", "stage", name="uq_retake_approval_stage"),
    sa.CheckConstraint("stage IN ('DEPARTMENT_REVIEW','SCHOOL_REVIEW')", name="ck_retake_stage"),
    sa.CheckConstraint("decision IN ('APPROVE','REJECT')", name="ck_retake_decision"),
)
retake_classes = sa.Table(
    "retake_classes",
    metadata,
    sa.Column("id", ID, primary_key=True),
    sa.Column("name", sa.String(80), nullable=False),
    sa.Column("course_id", ID, sa.ForeignKey("courses.id"), nullable=False),
    sa.Column("term_id", ID, sa.ForeignKey("academic_terms.id"), nullable=False),
    sa.Column("teacher_id", ID, sa.ForeignKey("users.id"), nullable=False),
    sa.Column("capacity", sa.Integer, nullable=False),
    sa.Column("room", sa.String(60), nullable=False),
    sa.Column("status", sa.String(10), nullable=False),
    sa.Column("created_by", ID, sa.ForeignKey("users.id"), nullable=False),
    sa.Column("created_at", UTCDateTime(), nullable=False),
    sa.UniqueConstraint("term_id", "name", name="uq_retake_class_name"),
    sa.CheckConstraint("capacity BETWEEN 1 AND 200", name="ck_class_capacity"),
    sa.CheckConstraint("status IN ('OPEN','CLOSED')", name="ck_class_status"),
)
retake_slots = sa.Table(
    "retake_class_time_slots",
    metadata,
    sa.Column("id", ID, primary_key=True),
    sa.Column("class_id", ID, sa.ForeignKey("retake_classes.id"), nullable=False),
    sa.Column("start_week", sa.Integer, nullable=False),
    sa.Column("end_week", sa.Integer, nullable=False),
    sa.Column("weekday", sa.Integer, nullable=False),
    sa.Column("start_period", sa.Integer, nullable=False),
    sa.Column("end_period", sa.Integer, nullable=False),
    sa.CheckConstraint(
        "start_week>=1 AND end_week>=start_week AND end_week<=30 AND weekday BETWEEN 1 AND 7 AND start_period>=1 AND end_period>=start_period AND end_period<=12",
        name="ck_retake_slot",
    ),
)
retake_enrollments = sa.Table(
    "retake_enrollments",
    metadata,
    sa.Column("id", ID, primary_key=True),
    sa.Column(
        "application_id", ID, sa.ForeignKey("retake_applications.id"), nullable=False, unique=True
    ),
    sa.Column("student_id", ID, sa.ForeignKey("users.id"), nullable=False),
    sa.Column("class_id", ID, sa.ForeignKey("retake_classes.id"), nullable=False),
    sa.Column("created_at", UTCDateTime(), nullable=False),
    sa.UniqueConstraint("student_id", "class_id", name="uq_student_retake_class"),
)
notifications.append_column(
    sa.Column("retake_application_id", ID, sa.ForeignKey("retake_applications.id"))
)

# M3: current values plus append-only revision and archive evidence.
exam_arrangements = sa.Table(
    "deferral_exam_arrangements",
    metadata,
    sa.Column("id", ID, primary_key=True),
    sa.Column(
        "application_id", ID, sa.ForeignKey("deferral_applications.id"), nullable=False, unique=True
    ),
    sa.Column("starts_at", UTCDateTime(), nullable=False),
    sa.Column("ends_at", UTCDateTime(), nullable=False),
    sa.Column("room", sa.String(60), nullable=False),
    sa.Column("version", sa.Integer, nullable=False),
    sa.Column("updated_by", ID, sa.ForeignKey("users.id"), nullable=False),
    sa.Column("updated_at", UTCDateTime(), nullable=False),
    sa.CheckConstraint("ends_at>starts_at AND version>=1", name="ck_exam_arrangement"),
    sa.Index("idx_exam_interval", "starts_at", "ends_at"),
)
exam_revisions = sa.Table(
    "deferral_exam_revisions",
    metadata,
    sa.Column("id", ID, primary_key=True),
    sa.Column("arrangement_id", ID, sa.ForeignKey("deferral_exam_arrangements.id"), nullable=False),
    sa.Column("version", sa.Integer, nullable=False),
    sa.Column("starts_at", UTCDateTime(), nullable=False),
    sa.Column("ends_at", UTCDateTime(), nullable=False),
    sa.Column("room", sa.String(60), nullable=False),
    sa.Column("reason", sa.String(500), nullable=False),
    sa.Column("operator_id", ID, sa.ForeignKey("users.id"), nullable=False),
    sa.Column("created_at", UTCDateTime(), nullable=False),
    sa.UniqueConstraint("arrangement_id", "version", name="uq_exam_revision"),
)
retake_grades = sa.Table(
    "retake_grades",
    metadata,
    sa.Column("id", ID, primary_key=True),
    sa.Column(
        "enrollment_id", ID, sa.ForeignKey("retake_enrollments.id"), nullable=False, unique=True
    ),
    sa.Column("score", sa.Numeric(5, 2), nullable=False),
    sa.Column("version", sa.Integer, nullable=False),
    sa.Column("updated_by", ID, sa.ForeignKey("users.id"), nullable=False),
    sa.Column("updated_at", UTCDateTime(), nullable=False),
    sa.CheckConstraint("score BETWEEN 0 AND 100 AND version>=1", name="ck_retake_grade"),
)
grade_revisions = sa.Table(
    "retake_grade_revisions",
    metadata,
    sa.Column("id", ID, primary_key=True),
    sa.Column("grade_id", ID, sa.ForeignKey("retake_grades.id"), nullable=False),
    sa.Column("version", sa.Integer, nullable=False),
    sa.Column("old_score", sa.Numeric(5, 2)),
    sa.Column("score", sa.Numeric(5, 2), nullable=False),
    sa.Column("reason", sa.String(500), nullable=False),
    sa.Column("operator_id", ID, sa.ForeignKey("users.id"), nullable=False),
    sa.Column("created_at", UTCDateTime(), nullable=False),
    sa.UniqueConstraint("grade_id", "version", name="uq_grade_revision"),
    sa.CheckConstraint(
        "score BETWEEN 0 AND 100 AND (old_score IS NULL OR old_score BETWEEN 0 AND 100)",
        name="ck_grade_revision_score",
    ),
)
grade_archives = sa.Table(
    "retake_grade_archives",
    metadata,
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
    sa.Column("archived_at", UTCDateTime(), nullable=False),
    sa.CheckConstraint(
        "score BETWEEN 0 AND 100 AND original_score BETWEEN 0 AND 100 AND grade_version>=1",
        name="ck_archive_score",
    ),
)

# M4 configuration and reminder evidence. No personal material is stored in assistance logs.
rule_settings = sa.Table(
    "rule_settings",
    metadata,
    sa.Column("id", sa.Integer, primary_key=True, autoincrement=False),
    sa.Column("version", sa.Integer, nullable=False),
    sa.Column("rules", sa.JSON, nullable=False),
    sa.Column("updated_by", ID, sa.ForeignKey("users.id")),
    sa.Column("updated_at", UTCDateTime(), nullable=False),
    sa.CheckConstraint("id=1 AND version>=1", name="ck_rule_singleton"),
)
rule_revisions = sa.Table(
    "rule_revisions",
    metadata,
    sa.Column("id", ID, primary_key=True),
    sa.Column("version", sa.Integer, nullable=False, unique=True),
    sa.Column("rules", sa.JSON, nullable=False),
    sa.Column("reason", sa.String(500), nullable=False),
    sa.Column("operator_id", ID, sa.ForeignKey("users.id")),
    sa.Column("created_at", UTCDateTime(), nullable=False),
)
reminder_deliveries = sa.Table(
    "reminder_deliveries",
    metadata,
    sa.Column("id", ID, primary_key=True),
    sa.Column("source", sa.String(10), nullable=False),
    sa.Column("application_id", ID, nullable=False),
    sa.Column("stage", sa.String(30), nullable=False),
    sa.Column("stage_started_at", UTCDateTime(), nullable=False),
    sa.Column("recipient_id", ID, sa.ForeignKey("users.id"), nullable=False),
    sa.Column("last_sent_at", UTCDateTime(), nullable=False),
    sa.Column("delivery_count", sa.Integer, nullable=False),
    sa.UniqueConstraint(
        "source",
        "application_id",
        "stage",
        "stage_started_at",
        "recipient_id",
        name="uq_reminder_stage_recipient",
    ),
    sa.CheckConstraint(
        "source IN ('DEFERRAL','RETAKE') AND delivery_count>=1", name="ck_reminder_delivery"
    ),
)
reminder_events = sa.Table(
    "reminder_events",
    metadata,
    sa.Column("id", ID, primary_key=True),
    sa.Column("delivery_id", ID, sa.ForeignKey("reminder_deliveries.id"), nullable=False),
    sa.Column("notice_id", ID, sa.ForeignKey("notifications.id"), nullable=False, unique=True),
    sa.Column("rule_version", sa.Integer, nullable=False),
    sa.Column("age_hours", sa.Numeric(12, 2), nullable=False),
    sa.Column("threshold_hours", sa.Integer, nullable=False),
    sa.Column("created_at", UTCDateTime(), nullable=False),
)
reminder_runs = sa.Table(
    "reminder_runs",
    metadata,
    sa.Column("id", ID, primary_key=True),
    sa.Column("trigger", sa.String(10), nullable=False),
    sa.Column("operator_id", ID, sa.ForeignKey("users.id")),
    sa.Column("rule_version", sa.Integer, nullable=False),
    sa.Column("examined", sa.Integer, nullable=False),
    sa.Column("sent", sa.Integer, nullable=False),
    sa.Column("suppressed", sa.Integer, nullable=False),
    sa.Column("enabled", sa.Boolean, nullable=False),
    sa.Column("created_at", UTCDateTime(), nullable=False),
)
assistance_logs = sa.Table(
    "assistance_logs",
    metadata,
    sa.Column("id", ID, primary_key=True),
    sa.Column("actor_id", ID, sa.ForeignKey("users.id"), nullable=False),
    sa.Column("topic", sa.String(40), nullable=False),
    sa.Column("outcome", sa.String(20), nullable=False),
    sa.Column("knowledge_version", sa.String(30), nullable=False),
    sa.Column("rule_version", sa.Integer),
    sa.Column("created_at", UTCDateTime(), nullable=False),
)

# Completeness phase: priority, escalation snapshots and validation traces.
for column in (
    sa.Column("category", sa.String(10), nullable=False, server_default="NORMAL"),
    sa.Column("priority", sa.Integer, nullable=False, server_default="0"),
    sa.Column("warning_level", sa.Integer, nullable=False, server_default="0"),
):
    notifications.append_column(column)
reminder_deliveries.append_column(
    sa.Column("last_level", sa.Integer, nullable=False, server_default="1")
)
reminder_events.append_column(
    sa.Column("warning_level", sa.Integer, nullable=False, server_default="1")
)
reminder_events.append_column(
    sa.Column("is_escalated", sa.Boolean, nullable=False, server_default=sa.false())
)
validation_audits = sa.Table(
    "validation_audits",
    metadata,
    sa.Column("id", ID, primary_key=True),
    sa.Column("request_id", sa.String(36), nullable=False),
    sa.Column("actor_id", ID, sa.ForeignKey("users.id")),
    sa.Column("actor_role", sa.String(30)),
    sa.Column("department_id", ID, sa.ForeignKey("departments.id")),
    sa.Column("action", sa.String(100), nullable=False),
    sa.Column("outcome", sa.String(10), nullable=False),
    sa.Column("http_status", sa.Integer, nullable=False),
    sa.Column("rule_version", sa.Integer),
    sa.Column("checks", sa.JSON, nullable=False),
    sa.Column("created_at", UTCDateTime(), nullable=False),
    sa.Index("idx_validation_scope", "department_id", "id"),
)
