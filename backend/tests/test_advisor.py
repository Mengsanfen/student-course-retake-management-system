import json
from dataclasses import replace
from datetime import timedelta

import pytest
from sqlalchemy import event, func, select, update

from app import advisor_model
from app import models as m
from app.advisor_model import Preferences
from app.database import transaction
from app.security import utcnow
from tests.test_retake import approved, class_on, enroll, meta
from tests.test_workflow import csrf, login


def ask(client, **changes):
    body = {"enrollmentId": 4, "termId": changes.get("termId") or meta(client)["terms"][0]["id"]}
    body.update(changes)
    return client.post("/api/v1/assistance/retake-advice", json=body, headers=csrf(client))


def test_advice_explains_conflicts_before_approval_and_does_not_mutate_business(client, system):
    login(client)
    with transaction(system[1]) as c:
        before = {
            t.name: c.scalar(select(func.count()).select_from(t))
            for t in (
                m.retakes,
                m.retake_enrollments,
                m.notifications,
            )
        }
    result = ask(client)
    assert result.status_code == 200, result.text
    data = result.json()
    assert data["canApply"] and not data["canSelect"]
    assert data["mode"] == "RULE_BASED"
    assert len(data["candidates"]) == 3
    monday = next(c for c in data["candidates"] if c["class"]["slots"][0]["weekday"] == 1)
    assert not monday["feasible"] and monday["conflicts"][0]["source"] == "REGULAR"
    saturday = next(c for c in data["candidates"] if c["class"]["slots"][0]["weekday"] == 6)
    assert data["recommendedClassId"] == saturday["class"]["id"]
    assert saturday["feasible"] and not saturday["selectable"]
    with transaction(system[1]) as c:
        assert before == {
            t.name: c.scalar(select(func.count()).select_from(t))
            for t in (
                m.retakes,
                m.retake_enrollments,
                m.notifications,
            )
        }
        evidence = c.execute(select(m.assistance_logs)).mappings().all()
    assert evidence[-1]["topic"] == "retake-advice"
    assert evidence[-1]["knowledge_version"] == "retake-advisor-v1"


def test_preferences_soft_rank_and_explicit_rules_override_model(client, monkeypatch):
    login(client)
    sunday = class_on(client, 7)
    data = ask(client, preferredWeekdays=[7, 7]).json()
    assert data["recommendedClassId"] == sunday["id"]
    assert data["preferences"]["preferredWeekdays"] == [7]
    monkeypatch.setattr(
        advisor_model,
        "extract_preferences",
        lambda *a: Preferences(preferredWeekdays=[6], avoidPeriods=[3, 4]),
    )
    data = ask(client, preferredWeekdays=[7], question="周六，避开3和4节", useModel=True).json()
    assert data["mode"] == "MODEL_PREFERENCES" and data["modelStatus"] == "USED"
    assert data["preferences"] == {"preferredWeekdays": [7], "avoidPeriods": [3, 4]}
    assert data["recommendedClassId"] == sunday["id"]


def test_approved_advice_agrees_with_final_selection_and_enrolled_is_not_selectable(client):
    application_id = approved(client)
    data = ask(client, preferredWeekdays=[7]).json()
    assert not data["canApply"] and data["canSelect"]
    assert data["existingApplication"]["id"] == application_id
    target = data["recommendedClassId"]
    assert next(c for c in data["candidates"] if c["class"]["id"] == target)["selectable"]
    assert enroll(client, application_id, target).status_code == 201
    after = ask(client).json()
    assert not after["canSelect"]
    assert not any(c["selectable"] for c in after["candidates"])


@pytest.mark.parametrize("username", ["teacher01", "dept01", "admin"])
def test_advisor_student_only(client, username):
    login(client, username)
    assert ask(client).status_code == 403


def test_advisor_ownership_csrf_anonymous_and_input_validation(client):
    assert (
        client.post(
            "/api/v1/assistance/retake-advice",
            json={"enrollmentId": 4, "termId": 1},
            headers=csrf(client),
        ).status_code
        == 401
    )
    login(client)
    assert ask(client, enrollmentId=6).status_code == 403
    assert ask(client, enrollmentId=999999).status_code == 404
    assert ask(client, termId=999999).status_code == 404
    for body in (
        {"preferredWeekdays": [8]},
        {"avoidPeriods": [0]},
        {"useModel": "true"},
        {"preferredWeekdays": [True]},
        {"studentId": 2},
        {"question": "x" * 201},
    ):
        assert ask(client, **body).status_code == 400
    assert client.post("/api/v1/assistance/retake-advice", json={}).status_code == 403


@pytest.mark.parametrize("score", [None, 60, 100])
def test_nonfailed_enrollment_does_not_become_eligible(client, system, score):
    login(client)
    with transaction(system[1], write=True) as c:
        c.execute(update(m.enrollments).where(m.enrollments.c.id == 4).values(score=score))
    data = ask(client).json()
    assert not data["canApply"] and not data["canSelect"]
    assert any("不及格" in r for r in data["eligibilityReasons"])


def test_paused_full_no_candidates_and_no_feasible_result(client, system):
    login(client)
    with transaction(system[1], write=True) as c:
        c.execute(
            update(m.retake_classes)
            .where(m.retake_classes.c.capacity == 20)
            .values(status="CLOSED")
        )
        c.execute(
            update(m.retake_classes).where(m.retake_classes.c.capacity == 1).values(status="CLOSED")
        )
    data = ask(client).json()
    assert data["recommendedClassId"] is None and data["outcome"] == "NO_FEASIBLE_CLASS"
    assert all(not c["feasible"] for c in data["candidates"])
    with transaction(system[1], write=True) as c:
        c.execute(update(m.courses).where(m.courses.c.id == 4).values(is_enabled=False))
    assert not ask(client).json()["canApply"]


def test_full_class_not_recommended_and_no_matching_classes(client, system):
    with transaction(system[1], write=True) as c:
        c.execute(m.enrollments.insert().values(id=7, student_id=2, offering_id=4, score=40))
    app_id = approved(client, "20240002", enrollment=7)
    sunday = class_on(client, 7)
    assert enroll(client, app_id, sunday["id"]).status_code == 201
    login(client)
    data = ask(client, preferredWeekdays=[7]).json()
    full = next(c for c in data["candidates"] if c["class"]["id"] == sunday["id"])
    assert full["remainingSeats"] == 0 and not full["feasible"]
    assert data["recommendedClassId"] != sunday["id"]
    with transaction(system[1], write=True) as c:
        term_id = c.execute(
            m.academic_terms.insert().values(name="无开班演示学期", week_count=20)
        ).inserted_primary_key[0]
    empty = ask(client, termId=term_id).json()
    assert empty["candidates"] == [] and empty["recommendedClassId"] is None


def test_model_unconfigured_and_failure_do_not_block_advice(client, monkeypatch):
    login(client)
    assert ask(client, question="只选周日", useModel=True).json()["modelStatus"] == "NOT_CONFIGURED"

    def fail(*a, **k):
        raise TimeoutError("do not log question")

    monkeypatch.setattr(advisor_model, "extract_preferences", fail)
    data = ask(client, preferredWeekdays=[7], question="只选周日", useModel=True).json()
    assert data["modelStatus"] == "FALLBACK"
    assert data["preferences"]["preferredWeekdays"] == [7]
    # Existing best-effort audit behavior is tested independently in test_management.


def test_model_never_receives_business_context_and_disabled_never_calls_it(
    client, system, monkeypatch
):
    login(client)
    seen = []

    def extract(settings, text):
        seen.append(text)
        return Preferences(preferredWeekdays=[7], avoidPeriods=[])

    monkeypatch.setattr(advisor_model, "extract_preferences", extract)
    data = ask(client, question="只选周日", useModel=True).json()
    assert seen == ["只选周日"] and data["mode"] == "MODEL_PREFERENCES"
    with transaction(system[1], write=True) as c:
        rules = dict(c.execute(select(m.rule_settings.c.rules)).scalar_one())
        rules["assistanceEnabled"] = False
        c.execute(update(m.rule_settings).values(rules=rules))
    assert ask(client, question="不应调用", useModel=True).json()["outcome"] == "DISABLED"
    assert seen == ["只选周日"]


def test_ollama_contract_rejects_invented_actions_and_handles_bounded_response(system, monkeypatch):
    settings = replace(system[2], advisor_ollama_model="local-test-model")
    requests = []
    content = {"preferredWeekdays": [7], "avoidPeriods": [1, 2]}

    class Reply:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            pass

        def read(self, limit):
            assert limit == 16385
            return json.dumps({"done": True, "message": {"content": json.dumps(content)}}).encode()

    class Transport:
        def open(self, request, timeout):
            requests.append(request)
            assert timeout == 8
            return Reply()

    monkeypatch.setattr(advisor_model, "build_opener", lambda *a: Transport())
    result = advisor_model.extract_preferences(settings, "星期日，避开1、2节")
    assert result.preferredWeekdays == [7]
    request = requests[0]
    body = json.loads(request.data)
    assert request.full_url == "http://127.0.0.1:11434/api/chat"
    assert not body["stream"] and "tools" not in body
    assert body["messages"][1]["content"] == "星期日，避开1、2节"
    content["approveApplication"] = True
    with pytest.raises(ValueError):
        advisor_model.extract_preferences(settings, "自动批准")


def test_closed_window_blocks_new_application_but_not_approved_selection(client, system):
    approved(client)
    term_id = meta(client)["terms"][0]["id"]
    now = utcnow()
    with transaction(system[1], write=True) as c:
        rules = dict(c.execute(select(m.rule_settings.c.rules)).scalar_one())
        rules.update(
            retakeOpensAt=(now - timedelta(days=2)).isoformat(),
            retakeClosesAt=(now - timedelta(days=1)).isoformat(),
        )
        c.execute(update(m.rule_settings).values(rules=rules))
    data = ask(client).json()
    assert not data["canApply"] and data["canSelect"]
    assert any("窗口" in reason for reason in data["eligibilityReasons"])
    with transaction(system[1], write=True) as c:
        c.execute(update(m.academic_terms).values(is_enabled=False))
    assert ask(client, termId=term_id).json()["canSelect"]


def test_advisor_audit_failure_is_auxiliary_and_does_not_lose_result(client, system):
    login(client)

    def fail(connection, cursor, statement, parameters, context, many):
        if statement.startswith("INSERT INTO assistance_logs"):
            raise RuntimeError("simulated advisor audit failure")

    event.listen(system[1], "before_cursor_execute", fail)
    try:
        assert ask(client).json()["recommendedClassId"] is not None
    finally:
        event.remove(system[1], "before_cursor_execute", fail)
