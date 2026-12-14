"""Priority, escalation and append-only validation audit; preserve all old columns."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.mysql import DATETIME

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade():
    for name, columns in (
        (
            "notifications",
            [
                sa.Column("category", sa.String(10), nullable=False, server_default="NORMAL"),
                sa.Column("priority", sa.Integer, nullable=False, server_default="0"),
                sa.Column("warning_level", sa.Integer, nullable=False, server_default="0"),
            ],
        ),
        (
            "reminder_deliveries",
            [sa.Column("last_level", sa.Integer, nullable=False, server_default="1")],
        ),
        (
            "reminder_events",
            [
                sa.Column("warning_level", sa.Integer, nullable=False, server_default="1"),
                sa.Column("is_escalated", sa.Boolean, nullable=False, server_default=sa.false()),
            ],
        ),
    ):
        with op.batch_alter_table(name) as batch:
            for column in columns:
                batch.add_column(column)
    identifier = sa.BigInteger().with_variant(sa.Integer, "sqlite")
    op.create_table(
        "validation_audits",
        sa.Column("id", identifier, primary_key=True),
        sa.Column("request_id", sa.String(36), nullable=False),
        sa.Column("actor_id", identifier, sa.ForeignKey("users.id")),
        sa.Column("actor_role", sa.String(30)),
        sa.Column("department_id", identifier, sa.ForeignKey("departments.id")),
        sa.Column("action", sa.String(100), nullable=False),
        sa.Column("outcome", sa.String(10), nullable=False),
        sa.Column("http_status", sa.Integer, nullable=False),
        sa.Column("rule_version", sa.Integer),
        sa.Column("checks", sa.JSON, nullable=False),
        sa.Column(
            "created_at", sa.DateTime().with_variant(DATETIME(fsp=6), "mysql"), nullable=False
        ),
    )
    op.create_index("idx_validation_scope", "validation_audits", ["department_id", "id"])
    # New Rules fields have defaults. Historical JSON and revisions stay byte-for-byte intact.


def downgrade():
    connection = op.get_bind()
    for query in (
        "SELECT COUNT(*) FROM validation_audits",
        "SELECT COUNT(*) FROM reminder_deliveries WHERE last_level<>1",
        "SELECT COUNT(*) FROM reminder_events WHERE warning_level<>1 OR is_escalated=true",
        "SELECT COUNT(*) FROM notifications WHERE priority<>0 OR category<>'NORMAL' OR warning_level<>0",
    ):
        if connection.scalar(sa.text(query)):
            raise RuntimeError("Completeness evidence exists; refusing destructive downgrade")
    op.drop_table("validation_audits")
    for name, columns in (
        ("reminder_events", ("is_escalated", "warning_level")),
        ("reminder_deliveries", ("last_level",)),
        ("notifications", ("warning_level", "priority", "category")),
    ):
        with op.batch_alter_table(name) as batch:
            for column in columns:
                batch.drop_column(column)
