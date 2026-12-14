"""Versioned master data and redacted maintenance audit."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.mysql import DATETIME

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None
TABLES = ("departments", "users", "courses", "academic_terms")


def upgrade():
    for name in TABLES:
        with op.batch_alter_table(name) as batch:
            batch.add_column(
                sa.Column("is_enabled", sa.Boolean, nullable=False, server_default=sa.true())
            )
            batch.add_column(sa.Column("version", sa.Integer, nullable=False, server_default="1"))
    identifier = sa.BigInteger().with_variant(sa.Integer, "sqlite")
    op.create_table(
        "master_data_audits",
        sa.Column("id", identifier, primary_key=True),
        sa.Column("resource", sa.String(20), nullable=False),
        sa.Column("record_id", identifier, nullable=False),
        sa.Column("action", sa.String(20), nullable=False),
        sa.Column("before_values", sa.JSON),
        sa.Column("after_values", sa.JSON, nullable=False),
        sa.Column("reason", sa.String(500), nullable=False),
        sa.Column("operator_id", identifier, sa.ForeignKey("users.id"), nullable=False),
        sa.Column(
            "created_at", sa.DateTime().with_variant(DATETIME(fsp=6), "mysql"), nullable=False
        ),
    )
    op.create_index("idx_master_audit", "master_data_audits", ["resource", "record_id", "id"])


def downgrade():
    connection = op.get_bind()
    if connection.scalar(sa.text("SELECT COUNT(*) FROM master_data_audits")):
        raise RuntimeError("Master data evidence exists; refusing destructive downgrade")
    for name in TABLES:
        if connection.scalar(
            sa.text(f"SELECT COUNT(*) FROM {name} WHERE version<>1 OR is_enabled=false")
        ):
            raise RuntimeError("Master data was modified; refusing destructive downgrade")
    op.drop_table("master_data_audits")
    for name in reversed(TABLES):
        with op.batch_alter_table(name) as batch:
            batch.drop_column("version")
            batch.drop_column("is_enabled")
