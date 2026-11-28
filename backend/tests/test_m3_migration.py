from alembic import command
from alembic.config import Config
from sqlalchemy import MetaData, select, text

from app import models as m
from app.config import BACKEND_ROOT
from app.database import transaction
from app.manage import seed_demo, upgrade
from app.security import utcnow


def test_populated_m2_upgrade_preserves_every_column_and_foreign_keys(system):
    # This test runs on both engines. Downgrade only this fixture's empty M3 tables,
    # populate linked M2 evidence, then compare all old table rows after upgrade.
    engine, settings = system[1:]
    config = Config(str(BACKEND_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_ROOT / "migrations"))
    with engine.connect() as connection:
        config.attributes["connection"] = connection
        command.downgrade(config, "0002")
    seed_demo(engine, settings)
    now = utcnow()
    with transaction(engine, write=True) as connection:
        material = connection.execute(
            m.attachments.insert().values(
                owner_id=1,
                storage_name="migration-fixture",
                original_name="虚构材料.png",
                media_type="image/png",
                size_bytes=8,
                created_at=now,
            )
        ).inserted_primary_key[0]
        aid = connection.execute(
            m.applications.insert().values(
                enrollment_id=1,
                attachment_id=material,
                reason="迁移前的缓考申请与审核证据应完整保留",
                status="APPROVED",
                created_at=now,
                updated_at=now,
            )
        ).inserted_primary_key[0]
        connection.execute(
            m.approvals.insert().values(
                application_id=aid,
                reviewer_id=31,
                stage="SCHOOL_REVIEW",
                decision="APPROVE",
                comment="迁移证据",
                created_at=now,
            )
        )
        term_id = connection.scalar(select(m.academic_terms.c.id))
        class_id = connection.scalar(select(m.retake_classes.c.id))
        rid = connection.execute(
            m.retakes.insert().values(
                student_id=1,
                enrollment_id=4,
                course_id=4,
                term_id=term_id,
                reason="迁移前已选重修班，应保留原记录",
                status="ENROLLED",
                is_active=True,
                created_at=now,
                updated_at=now,
            )
        ).inserted_primary_key[0]
        connection.execute(
            m.retake_enrollments.insert().values(
                application_id=rid, student_id=1, class_id=class_id, created_at=now
            )
        )
        connection.execute(
            m.notifications.insert().values(
                recipient_id=1,
                title="迁移前通知",
                content="测试证据",
                application_id=aid,
                retake_application_id=rid,
                is_read=False,
                created_at=now,
            )
        )
    old = MetaData()
    old.reflect(engine)

    def snapshot():
        with engine.connect() as connection:
            return {
                table.name: sorted(
                    [tuple(str(v) for v in row) for row in connection.execute(select(table))]
                )
                for table in old.sorted_tables
                if table.name != "alembic_version"
            }

    before = snapshot()
    upgrade(engine)
    assert snapshot() == before
    with engine.connect() as connection:
        assert connection.scalar(text("SELECT version_num FROM alembic_version")) == "0003"
        if engine.dialect.name == "sqlite":
            assert connection.scalar(text("PRAGMA foreign_keys")) == 1
            assert connection.execute(text("PRAGMA foreign_key_check")).all() == []
