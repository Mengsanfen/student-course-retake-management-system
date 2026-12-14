import io
import json
from datetime import timedelta
from xml.etree import ElementTree as ET
from zipfile import ZipFile

import pytest
from sqlalchemy import event, select, update

from app import models as m
from app import reminder_service as reminders
from app.database import transaction
from app.security import utcnow
from tests import test_management as mg
from tests import test_outcomes as o
from tests import test_retake as r
from tests import test_workflow as d

NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}


def sheet(response, number=1):
    assert response.status_code == 200, response.text[:100] if response.status_code != 200 else ""
    assert response.headers["cache-control"] == "no-store"
    with ZipFile(io.BytesIO(response.content)) as archive:
        assert all(not name.endswith("vbaProject.bin") for name in archive.namelist())
        root = ET.fromstring(archive.read(f"xl/worksheets/sheet{number}.xml"))
        assert root.find(".//m:f", NS) is None
        return {c.attrib["r"]: c for c in root.findall(".//m:c", NS)}


def text(cell):
    return "".join(cell.itertext())


@pytest.mark.parametrize("user", ["20240001", "teacher01", "teacher02"])
def test_individual_and_rate_exports_are_admin_only(client, user):
    d.login(client, user)
    for path in (
        "statistics/roster",
        "statistics/roster.xlsx",
        "statistics/rates",
        "statistics/rates.xlsx",
        "validation-audits",
    ):
        assert client.get("/api/v1/" + path).status_code == 403


def test_roster_complete_rows_filters_scope_and_literal_identifiers(client, system):
    deferral = o.approved_exam(client)
    assert o.arrange(client, deferral).status_code == 200
    retake = o.enrolled(client)
    d.login(client, "teacher01")
    assert o.grade(client, retake, 0).status_code == 200
    with transaction(system[1]) as c:
        notice = (
            c.execute(
                select(m.notifications).where(m.notifications.c.title == "重修成绩待确认归档")
            )
            .mappings()
            .one()
        )
        assert notice["category"] == "TODO" and notice["priority"] == 1
    d.login(client, "admin")
    # Draft grades cannot appear in export.
    rows = client.get("/api/v1/statistics/roster").json()
    assert rows["total"] == 2
    assert next(x for x in rows["items"] if x["source"] == "RETAKE")["archivedScore"] is None
    assert o.archive(client, retake).status_code == 200
    with transaction(system[1], write=True) as c:
        c.execute(
            update(m.users)
            .where(m.users.c.id == 1)
            .values(username="00000001", display_name="=literal")
        )
    result = client.get("/api/v1/statistics/roster?source=RETAKE&status=ARCHIVED")
    row = result.json()["items"][0]
    assert result.json()["total"] == 1 and row["id"] == retake and row["archivedScore"] == 0
    assert row["originalTerm"] and row["term"]
    assert not {"reason", "attachmentId", "password", "score", "comment"} & row.keys()
    cells = sheet(client.get("/api/v1/statistics/roster.xlsx?source=RETAKE&status=ARCHIVED"))
    assert text(cells["D5"]) == "00000001" and cells["D5"].attrib["t"] == "inlineStr"
    assert text(cells["E5"]) == "=literal" and cells["E5"].attrib["t"] == "inlineStr"
    assert float(text(cells["N5"])) == 0 and "t" not in cells["N5"].attrib
    target = r.class_on(client, 6)["id"]
    assert client.get(f"/api/v1/statistics/roster?classId={target}").json()["total"] == 1
    filters = {"className": " 周六班 ", "studentNumber": " 00000001 "}
    filtered = client.get("/api/v1/statistics/roster", params=filters).json()
    assert [entry["id"] for entry in filtered["items"]] == [retake]
    assert filtered["filters"]["studentNumber"] == "00000001"
    export = sheet(client.get("/api/v1/statistics/roster.xlsx", params=filters))
    assert text(export["D5"]) == "00000001" and "D6" not in export
    criteria = sheet(client.get("/api/v1/statistics/roster.xlsx", params=filters), 2)
    assert "00000001" in [text(cell) for cell in criteria.values()]
    for filters in ({"studentNumber": "0000000"}, {"className": "%"}, {"className": "_"}):
        assert client.get("/api/v1/statistics/roster", params=filters).json()["total"] == 0
    assert client.get("/api/v1/statistics/roster?source=DEFERRAL").json()["items"][0][
        "examStartsAt"
    ]
    d.login(client, "dept02")
    assert client.get("/api/v1/statistics/roster").json()["total"] == 0
    assert (
        client.get("/api/v1/statistics/roster?studentNumber=00000001&className=周六").json()[
            "total"
        ]
        == 0
    )
    for suffix in ("roster", "roster.xlsx", "rates", "rates.xlsx"):
        assert client.get(f"/api/v1/statistics/{suffix}?departmentId=1").status_code == 403


def test_roster_pagination_empty_and_time_bounds(client, system):
    d.login(client)
    aid = d.create(client)
    with transaction(system[1]) as c:
        when = c.scalar(select(m.applications.c.created_at).where(m.applications.c.id == aid))
    d.login(client, "admin")
    assert client.get("/api/v1/statistics/roster?page=2&size=1").json()["items"] == []
    assert (
        client.get("/api/v1/statistics/roster", params={"createdFrom": when.isoformat()}).json()[
            "total"
        ]
        == 1
    )
    assert (
        client.get("/api/v1/statistics/roster", params={"createdTo": when.isoformat()}).json()[
            "total"
        ]
        == 0
    )
    assert client.get("/api/v1/statistics/roster?status=UNKNOWN").status_code == 422
    cells = sheet(client.get("/api/v1/statistics/roster.xlsx?status=ARCHIVED"))
    assert "A4" in cells and "A5" not in cells


def test_rates_deduplicate_original_units_not_target_terms_or_applications(client, system):
    o.approved_exam(client)
    r.approved(client)
    d.login(client, "admin")
    baseline = client.get("/api/v1/statistics/rates").json()
    assert baseline["total"]["populationUnits"] == 6
    assert baseline["total"]["deferralUnits"] == baseline["total"]["retakeUnits"] == 1
    assert baseline["total"]["deferralRate"] == baseline["total"]["retakeRate"] == 16.67
    with transaction(system[1], write=True) as c:
        offering = dict(
            c.execute(select(m.offerings).where(m.offerings.c.id == 4)).mappings().one()
        )
        offering["id"] = 999
        c.execute(m.offerings.insert().values(**offering))
        c.execute(m.enrollments.insert().values(id=999, student_id=1, offering_id=999, score=10))
        c.execute(update(m.users).where(m.users.c.id == 1).values(is_enabled=False))
        # A further approved retake in another target term is still one original unit.
        original = dict(c.execute(select(m.retakes)).mappings().one())
        original.pop("id")
        c.execute(m.academic_terms.insert().values(id=999, name="另一个目标学期", week_count=18))
        original["term_id"] = 999
        c.execute(m.retakes.insert().values(**original))
    result = client.get("/api/v1/statistics/rates?dimension=course").json()
    assert result["total"] == baseline["total"]
    target = "另一个目标学期"
    assert (
        client.get("/api/v1/statistics/rates", params={"originalTerm": target}).json()["total"][
            "populationUnits"
        ]
        == 0
    )
    course = next(x for x in result["groups"] if x["retakeUnits"])
    assert course["retakeRate"] == 100
    cells = sheet(client.get("/api/v1/statistics/rates.xlsx?dimension=course"))
    assert float(text(cells["F5"])) == pytest.approx(0.1667)
    assert cells["F5"].attrib["s"] == "5"


def test_course_flags_keep_small_samples_and_share_export_scope(client, system):
    r.approved(client)
    d.login(client, "admin")
    unfiltered = client.get("/api/v1/statistics/rates").json()
    small = next(row for row in unfiltered["courseFlags"] if row["key"] == "4")
    assert small["retakeRate"] == 100 and small["flag"] == "LOW_SAMPLE"
    with transaction(system[1], write=True) as c:
        original = dict(c.execute(select(m.retakes)).mappings().one())
        original.pop("id")
        for index in range(2, 11):
            uid = 1000 + index
            student = dict(c.execute(select(m.users).where(m.users.c.id == 1)).mappings().one())
            student.update(id=uid, username=f"flag-{uid}", department_id=1)
            c.execute(m.users.insert().values(**student))
            c.execute(
                m.enrollments.insert().values(id=uid, student_id=uid, offering_id=4, score=20)
            )
            if index <= 3:
                c.execute(
                    m.retakes.insert().values(
                        **{**original, "student_id": uid, "enrollment_id": uid}
                    )
                )
    query = {"courseId": 4, "dimension": "department"}
    result = client.get("/api/v1/statistics/rates", params=query).json()
    assert result["retakeFlagRule"] == {"thresholdPercent": 30, "minimumUnits": 5}
    flagged = result["courseFlags"][0]
    assert (flagged["retakeUnits"], flagged["populationUnits"], flagged["flag"]) == (3, 10, "HIGH")
    workbook = sheet(client.get("/api/v1/statistics/rates.xlsx", params=query), 3)
    assert text(workbook["E4"]) == "高重修率" and float(text(workbook["D4"])) == 0.3
    assert client.get("/api/v1/statistics/rates?originalTerm=不存在").json()["courseFlags"] == []
    d.login(client, "dept02")
    assert client.get("/api/v1/statistics/rates", params=query).json()["courseFlags"] == []


def test_class_name_filter_preserves_teacher_scope_and_pagination(client):
    d.login(client, "admin")
    endpoint = "/api/v1/retake-classes"
    page = client.get(endpoint, params={"className": " 周六班 ", "size": 1}).json()
    assert page["total"] == 1 and "周六班" in page["items"][0]["name"]
    assert client.get(endpoint, params={"className": "%"}).json()["total"] == 0
    d.login(client, "teacher02")
    assert client.get(endpoint, params={"className": "周六班"}).json()["total"] == 0
    assert client.get(endpoint, params={"className": "周一班"}).json()["total"] == 1


def test_rates_exclude_pending_rejected_and_empty_is_null(client):
    d.login(client)
    aid = r.create_application(client)
    d.login(client, "dept01")
    assert r.review(client, aid, "REJECT", "不符合当前申请条件").status_code == 200
    d.login(client, "admin")
    total = client.get("/api/v1/statistics/rates").json()["total"]
    assert total["retakeUnits"] == 0 and total["retakeRate"] == 0
    assert (
        client.get("/api/v1/statistics/rates?courseId=999999").json()["total"]["retakeRate"] is None
    )


def test_escalation_boundaries_immediate_upgrade_dedup_and_priority(client, system):
    d.login(client)
    aid = d.create(client)
    d.login(client, "admin")
    assert mg.save(client, reviewTimeoutHours=1, reminderRepeatHours=24).status_code == 200
    now = utcnow()
    with transaction(system[1], write=True) as c:
        c.execute(update(m.applications).where(m.applications.c.id == aid).values(updated_at=now))
    engine = system[1]
    assert reminders.scan(engine, now=now + timedelta(minutes=59, seconds=59))["sent"] == 0
    assert reminders.scan(engine, now=now + timedelta(hours=1))["sent"] == 1
    assert reminders.scan(engine, now=now + timedelta(hours=2))["sent"] == 2
    assert reminders.scan(engine, now=now + timedelta(hours=3))["sent"] == 3
    assert reminders.scan(engine, now=now + timedelta(hours=3, seconds=1))["suppressed"] == 3
    with transaction(engine) as c:
        events = (
            c.execute(select(m.reminder_events).order_by(m.reminder_events.c.id)).mappings().all()
        )
        assert [e["warning_level"] for e in events] == [1, 2, 2, 3, 3, 3]
        assert sum(e["is_escalated"] for e in events) == 3
    d.login(client, "teacher01")
    notices = client.get("/api/v1/notifications?size=100").json()["items"]
    assert [n["priority"] for n in notices] == sorted(
        [n["priority"] for n in notices], reverse=True
    )
    assert notices[0]["category"] == "ALERT" and notices[0]["warningLevel"] == 3
    d.login(client, "dept02")
    assert not client.get("/api/v1/reminder-events").json()["items"]


def test_escalation_config_order_and_disabled_reminders(client, system):
    d.login(client, "admin")
    assert mg.save(client, warningMultiplier=4, criticalMultiplier=4).status_code == 400
    assert (
        mg.save(
            client, warningMultiplier=4, criticalMultiplier=5, remindersEnabled=False
        ).status_code
        == 200
    )
    assert reminders.scan(system[1])["enabled"] is False


def test_audit_success_rejection_dto_security_scope_and_redaction(client, system):
    d.login(client)
    assert r.apply(client).status_code == 201
    assert r.apply(client).status_code == 409
    assert (
        client.post(
            "/api/v1/retakes", json={"secret": "SENSITIVE"}, headers=d.csrf(client)
        ).status_code
        == 400
    )
    assert (
        client.post("/api/v1/retakes", json={}, headers={"X-CSRF-TOKEN": "SENSITIVE"}).status_code
        == 403
    )
    d.login(client, "dept01")
    result = client.get("/api/v1/validation-audits").json()
    assert any(row["outcome"] == "REJECTED" for row in result["items"])
    assert all(row["department_id"] == 1 for row in result["items"])
    d.login(client, "dept02")
    assert client.get("/api/v1/validation-audits").json()["total"] == 0
    d.login(client, "admin")
    rows = client.get("/api/v1/validation-audits?size=100").json()["items"]
    assert {"PASSED", "REJECTED"} <= {x["outcome"] for x in rows}
    assert any(x["outcome"] == "PASSED" and x["http_status"] == 201 for x in rows)
    assert any(x["rule_version"] == 1 and any(not c["passed"] for c in x["checks"]) for x in rows)
    serialized = json.dumps(rows, ensure_ascii=False)
    assert "SENSITIVE" not in serialized and r.REASON not in serialized
    assert len({row["request_id"] for row in rows}) == len(rows)


def test_conflict_and_advisor_decision_checks_are_persisted(client, system):
    aid = r.approved(client)
    assert r.check(client, aid, r.class_on(client, 1)["id"]).json()["allowed"] is False
    response = client.post(
        "/api/v1/assistance/retake-advice",
        json={
            "enrollmentId": 4,
            "termId": r.meta(client)["terms"][0]["id"],
            "question": "MY_PRIVATE_QUESTION",
        },
        headers=d.csrf(client),
    )
    assert response.status_code == 200
    with transaction(system[1]) as c:
        rows = c.execute(select(m.validation_audits)).mappings().all()
    conflict = next(x for x in rows if x["action"] == "retake_service.conflict_check")
    assert any(c["code"] == "SCHEDULE_INTERVAL" and not c["passed"] for c in conflict["checks"])
    advisor = next(x for x in rows if x["action"] == "retake_advisor.advise")
    assert any(c["code"] == "ADVISOR_RANKING" for c in advisor["checks"])
    assert "MY_PRIVATE_QUESTION" not in json.dumps([dict(r) for r in rows], default=str)


def test_audit_failure_rolls_back_business_and_notice(client, system):
    d.login(client)
    engine = system[1]
    before = mg.count(engine, m.notifications)

    def fail(connection, cursor, statement, parameters, context, many):
        if statement.lstrip().startswith("INSERT INTO validation_audits"):
            raise RuntimeError("simulated audit outage")

    event.listen(engine, "before_cursor_execute", fail)
    try:
        response = r.apply(client)
        assert response.status_code == 503 and response.json()["code"] == "AUDIT_UNAVAILABLE"
    finally:
        event.remove(engine, "before_cursor_execute", fail)
    assert mg.count(engine, m.retakes) == 0
    assert mg.count(engine, m.notifications) == before


def test_business_failure_audit_survives_rollback(client, system):
    d.login(client)
    engine = system[1]

    def fail(connection, cursor, statement, parameters, context, many):
        if statement.lstrip().startswith("INSERT INTO notifications"):
            raise RuntimeError("simulated notification outage")

    event.listen(engine, "before_cursor_execute", fail)
    try:
        with pytest.raises(RuntimeError, match="notification outage"):
            r.apply(client)
    finally:
        event.remove(engine, "before_cursor_execute", fail)
    assert mg.count(engine, m.retakes) == 0
    with transaction(engine) as c:
        row = (
            c.execute(
                select(m.validation_audits).where(
                    m.validation_audits.c.action == "retake_service.submit"
                )
            )
            .mappings()
            .one()
        )
        assert row["outcome"] == "FAILED"
