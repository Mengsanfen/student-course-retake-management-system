"""Serve M4 browser acceptance against the local test schema only."""

import argparse
import os
import sys
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy.engine import make_url

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--scheduler", action="store_true", help="Enable automatic reminders (default: off)"
    )
    args = parser.parse_args()
    load_dotenv(ROOT / "backend/.env.mysql-test", override=False)
    parsed = make_url(os.environ.get("MYSQL_TEST_DATABASE_URL", ""))
    if (
        parsed.drivername != "mysql+pymysql"
        or parsed.database != "retake_management_test"
        or parsed.host not in {"127.0.0.1", "localhost"}
    ):
        raise RuntimeError("Only the local retake_management_test schema is allowed")
    # Validate before importing app.main, whose module-level app reads settings.
    os.environ["DATABASE_URL"] = os.environ["MYSQL_TEST_DATABASE_URL"]
    os.environ["UPLOAD_DIR"] = str(ROOT / ".runtime/m4-qa-uploads")
    os.environ["DEMO_MODE"] = "true"
    os.environ["REMINDER_SCHEDULER_ENABLED"] = "true" if args.scheduler else "false"
    os.environ["REMINDER_INTERVAL_SECONDS"] = "60"
    sys.path.insert(0, str(ROOT / "backend"))
    import uvicorn

    uvicorn.run("app.main:app", host="127.0.0.1", port=8081)


if __name__ == "__main__":
    main()
