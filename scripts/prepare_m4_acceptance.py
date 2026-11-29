"""Create fictional aged M4 fixtures only in the empty local test schema.

Run after isolated tests finish. Existing applications are never overwritten.
The timestamps are synthetic boundary fixtures, not real elapsed-time evidence.
"""

import json
import os
import sys
from datetime import timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from dotenv import load_dotenv  # noqa: E402
from sqlalchemy.engine import make_url  # noqa: E402


def main():
    load_dotenv(ROOT / "backend/.env.mysql-test", override=False)
    url = os.environ.get("MYSQL_TEST_DATABASE_URL", "")
    parsed = make_url(url)
    if (
        parsed.drivername != "mysql+pymysql"
        or parsed.database != "retake_management_test"
        or parsed.host not in {"127.0.0.1", "localhost"}
    ):
        raise RuntimeError("Only the local retake_management_test schema is allowed")
    os.environ["DATABASE_URL"] = url
    os.environ["UPLOAD_DIR"] = str(ROOT / ".runtime/m4-qa-uploads")
    from app import models as m
    from app.config import Settings
    from app.database import make_engine, transaction
    from app.main import create_app
    from app.manage import seed_demo, upgrade
    from app.security import utcnow
    from fastapi.testclient import TestClient
    from sqlalchemy import func, select, update
    from tests import test_outcomes as o
    from tests import test_retake as r
    from tests import test_workflow as d

    engine = make_engine(url)
    settings = Settings(
        database_url=url, upload_dir=ROOT / ".runtime/m4-qa-uploads", demo_mode=True
    )
    try:
        upgrade(engine)
        with transaction(engine) as connection:
            if any(
                connection.scalar(select(func.count()).select_from(table))
                for table in (m.applications, m.retakes)
            ):
                raise RuntimeError(
                    "Test applications exist; refusing to overwrite. Finish isolated test cleanup first."
                )
        seed_demo(engine, settings)
        with TestClient(create_app(settings, engine=engine)) as client:
            d.login(client)
            teacher_pending = d.create(client)
            arrange_pending = o.approved_exam(client, enrollment=2)
            archived = o.enrolled(client)
            d.login(client, "teacher01")
            assert o.grade(client, archived, 82.25).status_code == 200
            d.login(client, "admin")
            assert o.archive(client, archived).status_code == 200
            with transaction(engine, write=True) as connection:
                connection.execute(
                    m.enrollments.insert().values(id=7, student_id=2, offering_id=4, score=52)
                )
            selection_pending = r.approved(client, "20240002", 7)
        aged = utcnow() - timedelta(hours=100)
        with transaction(engine, write=True) as connection:
            connection.execute(
                update(m.applications)
                .where(m.applications.c.id.in_([teacher_pending, arrange_pending]))
                .values(created_at=aged, updated_at=aged)
            )
            connection.execute(
                update(m.retakes)
                .where(m.retakes.c.id == selection_pending)
                .values(created_at=aged, updated_at=aged)
            )
        result = {
            "schema": parsed.database,
            "teacherPendingDeferral": teacher_pending,
            "arrangementPendingDeferral": arrange_pending,
            "archivedRetake": archived,
            "selectionPendingRetake": selection_pending,
            "syntheticAgeHours": 100,
            "expectedFirstScanRecipients": 3,
            "expectedArchivedAverage": 82.25,
        }
        (ROOT / ".runtime/m4-acceptance-fixture.json").write_text(
            json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(json.dumps(result, ensure_ascii=False))
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
