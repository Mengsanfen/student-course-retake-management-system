import pytest
from alembic import command
from sqlalchemy import MetaData, inspect, select, text

from app import models as m
from app.database import transaction
from app.manage import upgrade
from tests import test_master_migration as old
from tests import test_retake as r
from tests import test_workflow as d


def test_0006_preserves_every_old_column_and_defaults(system):
    engine = system[1]
    with engine.connect() as c:
        command.downgrade(old.config_for(c), "0005")
    metadata = MetaData()
    metadata.reflect(engine)
    def snapshot():
        with engine.connect() as c:
            return {t.name: sorted(tuple(str(v) for v in row) for row in c.execute(select(t)))
                    for t in metadata.sorted_tables if t.name != "alembic_version"}
    before = snapshot()
    upgrade(engine)
    assert snapshot() == before
    inspector = inspect(engine)
    assert "validation_audits" in inspector.get_table_names()
    for name, table in m.metadata.tables.items():
        assert {c["name"] for c in inspector.get_columns(name)} == set(table.c.keys())
    with transaction(engine) as c:
        assert c.scalar(text("SELECT version_num FROM alembic_version")) == "0006"


def test_0006_downgrade_refuses_to_destroy_validation_evidence(client, system):
    d.login(client)
    assert r.apply(client).status_code == 201
    with system[1].connect() as c:
        with pytest.raises(RuntimeError, match="Completeness evidence exists"):
            command.downgrade(old.config_for(c), "0005")
    assert "validation_audits" in inspect(system[1]).get_table_names()
