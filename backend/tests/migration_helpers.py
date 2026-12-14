"""Explicit removal of NEW-phase evidence in disposable historical-migration fixtures only."""

from sqlalchemy import update

from app import models as m
from app.database import transaction


def remove_new_fixture_evidence(engine):
    # Never used by app/migrations. Old migration tests must reach their intended revision.
    with transaction(engine, write=True) as connection:
        connection.execute(m.validation_audits.delete())
        connection.execute(
            update(m.notifications).values(category="NORMAL", priority=0, warning_level=0)
        )
        connection.execute(update(m.reminder_deliveries).values(last_level=1))
        connection.execute(update(m.reminder_events).values(warning_level=1, is_escalated=False))
