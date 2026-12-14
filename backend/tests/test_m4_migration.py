import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import MetaData, select, update

from app import models as m
from app.config import BACKEND_ROOT
from app.database import make_engine, transaction
from app.manage import upgrade
from app.sync_database import sync_empty_database
from tests import test_outcomes as o
from tests import test_workflow as d
from tests.migration_helpers import remove_new_fixture_evidence


def test_populated_m3_upgrade_preserves_archived_scores(system, client):
    aid = o.enrolled(client)
    d.login(client, "teacher01")
    assert o.grade(client, aid, 82.25).status_code == 200
    d.login(client, "admin")
    assert o.archive(client, aid).status_code == 200
    config = Config(str(BACKEND_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_ROOT / "migrations"))
    engine = system[1]
    remove_new_fixture_evidence(engine)
    with engine.connect() as connection:
        config.attributes["connection"] = connection
        command.downgrade(config, "0003")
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
        assert connection.scalar(select(m.grade_archives.c.score)) == 82.25
        assert connection.scalar(select(m.rule_settings.c.version)) == 1


def test_snapshot_import_rejects_nondefault_bootstrap_rules(system, tmp_path):
    target = make_engine(f"sqlite:///{(tmp_path / 'configured.sqlite3').as_posix()}")
    try:
        upgrade(target)
        with transaction(target, write=True) as connection:
            row = connection.execute(select(m.rule_settings)).mappings().one()
            values = {**row["rules"], "reviewTimeoutHours": 1}
            connection.execute(update(m.rule_settings).values(rules=values))
        with pytest.raises(RuntimeError, match="not empty"):
            sync_empty_database(system[1], target, system[2].upload_dir)
        with transaction(target) as connection:
            assert connection.scalar(select(m.rule_settings.c.rules))["reviewTimeoutHours"] == 1
    finally:
        target.dispose()
