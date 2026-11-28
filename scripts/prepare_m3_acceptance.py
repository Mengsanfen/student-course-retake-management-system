"""Prepare fictional, ungraded M3 browser fixtures in the local test schema only.

Run after pytest, with backend/.venv/Scripts/python.exe. Refuses existing
applications and never deletes records or connects to the business schema.
"""

import json
import os
import sys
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
        or parsed.host not in {"localhost", "127.0.0.1"}
    ):
        raise RuntimeError("Only the local retake_management_test schema is allowed")
    # Validate and select the test environment before importing app.main's default app.
    os.environ["DATABASE_URL"] = url
    os.environ["UPLOAD_DIR"] = str(ROOT / ".runtime/m3-qa-uploads")
    from app import models as m
    from app.config import Settings
    from app.database import make_engine, transaction
    from app.main import create_app
    from app.manage import seed_demo, upgrade
    from fastapi.testclient import TestClient
    from sqlalchemy import func, select
    from tests.test_outcomes import approved_exam, enrolled

    settings = Settings(
        database_url=url, upload_dir=ROOT / ".runtime/m3-qa-uploads", demo_mode=True
    )
    engine = make_engine(url)
    try:
        upgrade(engine)
        with transaction(engine) as connection:
            if any(
                connection.scalar(select(func.count()).select_from(table))
                for table in (m.applications, m.retakes)
            ):
                raise RuntimeError(
                    "Test applications already exist; refusing to overwrite. Run isolated pytest cleanup first."
                )
        seed_demo(engine, settings)
        with TestClient(create_app(settings, engine=engine)) as client:
            first = approved_exam(client)
            second = approved_exam(client, enrollment=2)
            retake_id = enrolled(client)
        report = {
            "schema": parsed.database,
            "deferralIds": [first, second],
            "retakeId": retake_id,
            "gradesPrepared": False,
            "arrangementsPrepared": False,
        }
        path = ROOT / ".runtime/m3-acceptance-fixture.json"
        path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps(report, ensure_ascii=False))
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
