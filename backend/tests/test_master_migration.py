import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import MetaData, select, text

from app import models as m
from app.config import BACKEND_ROOT
from app.database import transaction
from app.manage import upgrade
from tests import test_master_data as master
from tests import test_outcomes as o
from tests import test_workflow as d
from tests.migration_helpers import remove_new_fixture_evidence


def config_for(connection):
    config = Config(str(BACKEND_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_ROOT / "migrations"))
    config.attributes["connection"] = connection
    return config


def test_m4_upgrade_preserves_all_old_columns_and_archive(client, system):
    aid = o.enrolled(client)
    d.login(client, "teacher01")
    assert o.grade(client, aid, 82.25).status_code == 200
    d.login(client, "admin")
    assert o.archive(client, aid).status_code == 200
    engine = system[1]
    remove_new_fixture_evidence(engine)
    with engine.connect() as connection:
        command.downgrade(config_for(connection), "0004")
    old = MetaData()
    old.reflect(engine)

    def snapshot():
        with engine.connect() as connection:
            return {
                table.name: sorted(
                    tuple(str(v) for v in row) for row in connection.execute(select(table))
                )
                for table in old.sorted_tables
                if table.name != "alembic_version"
            }

    before = snapshot()
    upgrade(engine)
    assert snapshot() == before
    with transaction(engine) as connection:
        assert connection.scalar(text("SELECT version_num FROM alembic_version")) == "0006"
        for table in (m.users, m.departments, m.courses, m.academic_terms):
            assert all(
                row.is_enabled and row.version == 1 for row in connection.execute(select(table))
            )
        assert connection.scalar(select(m.grade_archives.c.score)) == 82.25


def test_downgrade_refuses_to_drop_master_evidence(client, system):
    d.login(client, "admin")
    assert master.create(client, "departments", name="保留证据学院").status_code == 201
    remove_new_fixture_evidence(system[1])
    # First reach 0005 successfully. MySQL DDL is not rolled back if a later
    # historical downgrade guard raises; do not combine two revisions here.
    with system[1].connect() as connection:
        command.downgrade(config_for(connection), "0005")
    with system[1].connect() as connection:
        with pytest.raises(RuntimeError, match="evidence exists"):
            command.downgrade(config_for(connection), "0004")
    upgrade(system[1])
    with transaction(system[1]) as connection:
        assert connection.scalar(select(m.master_audits.c.id))
