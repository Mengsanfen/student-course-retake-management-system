"""M4 versioned rules and reminder/assistance evidence."""

from datetime import UTC, datetime

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.mysql import DATETIME

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None
ID = sa.BigInteger().with_variant(sa.Integer, "sqlite")
TIME = sa.DateTime().with_variant(DATETIME(fsp=6), "mysql")
DEFAULTS = {
    "deferralAdvanceHours": 0,
    "retakeOpensAt": None,
    "retakeClosesAt": None,
    "reviewTimeoutHours": 48,
    "arrangementTimeoutHours": 72,
    "selectionTimeoutHours": 72,
    "gradeTimeoutDays": 30,
    "archiveTimeoutHours": 72,
    "reminderRepeatHours": 24,
    "remindersEnabled": True,
    "assistanceEnabled": True,
}


def upgrade():
    op.create_table(
        "rule_settings",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=False),
        sa.Column("version", sa.Integer, nullable=False),
        sa.Column("rules", sa.JSON, nullable=False),
        sa.Column("updated_by", ID, sa.ForeignKey("users.id")),
        sa.Column("updated_at", TIME, nullable=False),
        sa.CheckConstraint("id=1 AND version>=1", name="ck_rule_singleton"),
    )
    op.create_table(
        "rule_revisions",
        sa.Column("id", ID, primary_key=True),
        sa.Column("version", sa.Integer, nullable=False, unique=True),
        sa.Column("rules", sa.JSON, nullable=False),
        sa.Column("reason", sa.String(500), nullable=False),
        sa.Column("operator_id", ID, sa.ForeignKey("users.id")),
        sa.Column("created_at", TIME, nullable=False),
    )
    op.create_table(
        "reminder_deliveries",
        sa.Column("id", ID, primary_key=True),
        sa.Column("source", sa.String(10), nullable=False),
        sa.Column("application_id", ID, nullable=False),
        sa.Column("stage", sa.String(30), nullable=False),
        sa.Column("stage_started_at", TIME, nullable=False),
        sa.Column("recipient_id", ID, sa.ForeignKey("users.id"), nullable=False),
        sa.Column("last_sent_at", TIME, nullable=False),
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
    op.create_table(
        "reminder_events",
        sa.Column("id", ID, primary_key=True),
        sa.Column("delivery_id", ID, sa.ForeignKey("reminder_deliveries.id"), nullable=False),
        sa.Column("notice_id", ID, sa.ForeignKey("notifications.id"), nullable=False, unique=True),
        sa.Column("rule_version", sa.Integer, nullable=False),
        sa.Column("age_hours", sa.Numeric(12, 2), nullable=False),
        sa.Column("threshold_hours", sa.Integer, nullable=False),
        sa.Column("created_at", TIME, nullable=False),
    )
    op.create_table(
        "reminder_runs",
        sa.Column("id", ID, primary_key=True),
        sa.Column("trigger", sa.String(10), nullable=False),
        sa.Column("operator_id", ID, sa.ForeignKey("users.id")),
        sa.Column("rule_version", sa.Integer, nullable=False),
        sa.Column("examined", sa.Integer, nullable=False),
        sa.Column("sent", sa.Integer, nullable=False),
        sa.Column("suppressed", sa.Integer, nullable=False),
        sa.Column("enabled", sa.Boolean, nullable=False),
        sa.Column("created_at", TIME, nullable=False),
    )
    op.create_table(
        "assistance_logs",
        sa.Column("id", ID, primary_key=True),
        sa.Column("actor_id", ID, sa.ForeignKey("users.id"), nullable=False),
        sa.Column("topic", sa.String(40), nullable=False),
        sa.Column("outcome", sa.String(20), nullable=False),
        sa.Column("knowledge_version", sa.String(30), nullable=False),
        sa.Column("rule_version", sa.Integer),
        sa.Column("created_at", TIME, nullable=False),
    )
    now = datetime.now(UTC).replace(tzinfo=None)
    settings = sa.table(
        "rule_settings",
        sa.column("id", sa.Integer),
        sa.column("version", sa.Integer),
        sa.column("rules", sa.JSON),
        sa.column("updated_at", TIME),
    )
    revisions = sa.table(
        "rule_revisions",
        sa.column("version", sa.Integer),
        sa.column("rules", sa.JSON),
        sa.column("reason", sa.String),
        sa.column("created_at", TIME),
    )
    op.bulk_insert(settings, [dict(id=1, version=1, rules=DEFAULTS, updated_at=now)])
    op.bulk_insert(
        revisions, [dict(version=1, rules=DEFAULTS, reason="系统演示规则初始化", created_at=now)]
    )


def downgrade():
    bind = op.get_bind()
    for name in ("reminder_events", "reminder_runs", "assistance_logs"):
        if bind.scalar(sa.text("SELECT COUNT(*) FROM " + name)):
            raise RuntimeError("M4 contains operation evidence; use a verified backup.")
    if (bind.scalar(sa.text("SELECT MAX(version) FROM rule_settings")) or 1) > 1:
        raise RuntimeError("M4 rules have been revised; use a verified backup.")
    for name in (
        "assistance_logs",
        "reminder_runs",
        "reminder_events",
        "reminder_deliveries",
        "rule_revisions",
        "rule_settings",
    ):
        op.drop_table(name)
