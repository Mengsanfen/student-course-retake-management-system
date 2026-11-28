from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, update

from app import models as m
from app import outcome_service
from app.database import transaction
from app.security import utcnow
from tests import test_retake as r
from tests import test_workflow as d


def approved_exam(client, enrollment=1, student="20240001", teacher="teacher01"):
    d.login(client, student)
    response = d.submit(client, enrollment)
    assert response.status_code == 201, response.text
    aid = response.json()["application"]["id"]
    for user in (teacher, "dept01", "admin"):
        d.login(client, user)
        assert d.review(client, aid).status_code == 200
    return aid


def exam_body(**changes):
    body = dict(
        startsAt=(utcnow() + timedelta(days=50))
        .replace(hour=2, minute=0, second=0, microsecond=0)
        .isoformat(),
        durationMinutes=120,
        room="C301",
        expectedVersion=0,
        reason="教务统一安排缓考",
    )
    body.update(changes)
    return body


def arrange(client, aid, **changes):
    return client.post(
        f"/api/v1/deferral-arrangements/{aid}", json=exam_body(**changes), headers=d.csrf(client)
    )


def enrolled(client):
    aid = r.approved(client)
    response = r.enroll(client, aid, r.class_on(client, 6)["id"])
    assert response.status_code == 201, response.text
    return aid


def grade(client, aid, score=75, version=0, reason="依据期末考核录入成绩"):
    return client.post(
        f"/api/v1/retake-results/{aid}/grades",
        json=dict(score=score, expectedVersion=version, reason=reason),
        headers=d.csrf(client),
    )


def archive(client, aid, version=1, **changes):
    body = dict(expectedVersion=version, comment="已核对原始成绩与重修班级", confirm=True)
    body.update(changes)
    return client.post(f"/api/v1/retake-results/{aid}/archive", json=body, headers=d.csrf(client))


def result(client, aid):
    response = client.get(f"/api/v1/retake-results/{aid}")
    assert response.status_code == 200, response.text
    return response.json()


def test_arrangement_publish_adjust_history_and_notices(client, system):
    aid = approved_exam(client)
    response = arrange(client, aid, room=" c301 ")
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["application"]["status"] == "SCHEDULED"
    assert data["arrangement"]["room"] == "C301" and len(data["revisions"]) == 1
    start = data["arrangement"]["startsAt"]
    response = arrange(
        client,
        aid,
        expectedVersion=1,
        room="C302",
        reason="原教室维修，调整考试地点",
        startsAt=start,
    )
    assert response.status_code == 200, response.text
    assert [x["version"] for x in response.json()["revisions"]] == [2, 1]
    assert arrange(client, aid, expectedVersion=1).status_code == 409
    assert arrange(client, aid, expectedVersion=2, room="C302", startsAt=start).status_code == 409
    for user in ("20240001", "teacher01", "dept01"):
        d.login(client, user)
        assert (
            client.get(f"/api/v1/deferral-arrangements/{aid}").json()["arrangement"]["version"] == 2
        )
        assert client.get("/api/v1/deferrals").json()["items"][0]["status"] == "SCHEDULED"
    d.login(client)
    notices = client.get("/api/v1/notifications?size=100").json()["items"]
    assert (
        sum(n["title"].startswith("缓考安排已") and n["applicationId"] == aid for n in notices) == 2
    )
    with transaction(system[1]) as connection:
        assert connection.scalar(select(func.count()).select_from(m.exam_revisions)) == 2


@pytest.mark.parametrize("user", ["20240002", "teacher02", "dept02"])
def test_arrangement_read_scope(client, user):
    aid = approved_exam(client)
    d.login(client, user)
    assert client.get(f"/api/v1/deferral-arrangements/{aid}").status_code == 403
    assert client.get("/api/v1/deferral-arrangements").json()["total"] == 0


@pytest.mark.parametrize("user", ["20240001", "teacher01", "dept01"])
def test_only_school_can_schedule(client, user):
    aid = approved_exam(client)
    d.login(client, user)
    assert arrange(client, aid).status_code == 403


def test_pending_deferral_cannot_schedule_and_requires_csrf(client):
    d.login(client)
    aid = d.create(client)
    d.login(client, "admin")
    assert arrange(client, aid).status_code == 409
    assert client.post(f"/api/v1/deferral-arrangements/{aid}", json=exam_body()).status_code == 403
    assert client.get("/api/v1/deferral-arrangements").json()["total"] == 0


@pytest.mark.parametrize(
    "changes,status",
    [
        ({"startsAt": "2026-01-01T08:00:00"}, 400),
        ({"durationMinutes": 29}, 400),
        ({"durationMinutes": 241}, 400),
        ({"startsAt": "2020-01-01T08:00:00+08:00"}, 422),
        ({"startsAt": (utcnow() + timedelta(days=1)).isoformat()}, 422),
        ({"room": "   "}, 422),
        ({"reason": "  "}, 422),
    ],
)
def test_arrangement_validation(client, changes, status):
    aid = approved_exam(client)
    assert arrange(client, aid, **changes).status_code == status


def test_original_exam_conflict(client, system):
    aid = approved_exam(client)
    with transaction(system[1], write=True) as connection:
        at = connection.scalar(select(m.offerings.c.exam_at).where(m.offerings.c.id == 2))
    assert arrange(client, aid, startsAt=at.isoformat()).status_code == 409


def test_student_teacher_room_conflicts_and_boundary(client, system):
    first = approved_exam(client)
    second = approved_exam(client, enrollment=2)
    start = exam_body()["startsAt"]
    assert arrange(client, first, startsAt=start).status_code == 200
    assert arrange(client, second, startsAt=start, room="C999").status_code == 409
    # A different student and teacher still cannot occupy the same room.
    with transaction(system[1], write=True) as connection:
        connection.execute(m.enrollments.insert().values(id=7, student_id=2, offering_id=3))
    third = approved_exam(client, enrollment=7, student="20240002", teacher="teacher02")
    assert arrange(client, third, startsAt=start, room="c301").status_code == 409
    assert arrange(client, third, startsAt=start, room="C888").status_code == 200
    from datetime import datetime

    adjacent = (datetime.fromisoformat(start) + timedelta(hours=2)).isoformat()
    assert arrange(client, second, startsAt=adjacent).status_code == 200


def test_started_exam_cannot_be_rewritten(client, system):
    aid = approved_exam(client)
    assert arrange(client, aid).status_code == 200
    with transaction(system[1], write=True) as connection:
        connection.execute(
            update(m.exam_arrangements).values(starts_at=utcnow() - timedelta(minutes=1))
        )
    assert arrange(client, aid, expectedVersion=1, room="D101").status_code == 409


def test_arrangement_rolls_back_when_notification_fails(client, system, monkeypatch):
    aid = approved_exam(client)

    def fail(*args, **kwargs):
        raise RuntimeError("simulated notice failure")

    monkeypatch.setattr(outcome_service.dr, "notify", fail)
    with pytest.raises(RuntimeError, match="simulated"):
        arrange(client, aid)
    with transaction(system[1]) as connection:
        assert connection.scalar(select(func.count()).select_from(m.exam_arrangements)) == 0
        assert (
            connection.scalar(select(m.applications.c.status).where(m.applications.c.id == aid))
            == "APPROVED"
        )


def test_grade_record_revision_archive_and_original_preserved(client, system):
    aid = enrolled(client)
    assert result(client, aid)["score"] is None
    d.login(client, "teacher01")
    response = grade(client, aid, 0)
    assert response.status_code == 200, response.text
    assert response.json()["score"] == 0 and response.json()["version"] == 1
    assert grade(client, aid, 82.25, 1, "复核答卷后更正总分").status_code == 200
    assert grade(client, aid, 66, 1).status_code == 409
    assert grade(client, aid, 82.25, 2).status_code == 409
    d.login(client)
    hidden = result(client, aid)
    assert hidden["score"] is None and hidden["revisions"] == []
    assert client.get("/api/v1/retake-results").json()["items"][0]["score"] is None
    d.login(client, "admin")
    assert archive(client, aid, 1).status_code == 409
    data = archive(client, aid, 2).json()
    assert data["application"]["status"] == "ARCHIVED"
    assert data["archive"]["score"] == 82.25 and data["archive"]["originalScore"] == 52
    assert data["archive"]["gradeVersion"] == 2
    assert [(x["oldScore"], x["score"]) for x in data["revisions"]] == [(0, 82.25), (None, 0)]
    assert archive(client, aid, 2).status_code == 409
    d.login(client, "teacher01")
    assert grade(client, aid, 90, 2).status_code == 409
    d.login(client)
    assert result(client, aid)["score"] == 82.25
    assert client.get("/api/v1/retake-results?status=ARCHIVED").json()["total"] == 1
    notices = client.get("/api/v1/notifications?size=100").json()["items"]
    assert any(n["title"] == "重修成绩已归档" and n["retakeApplicationId"] == aid for n in notices)
    with transaction(system[1]) as connection:
        assert connection.scalar(select(m.enrollments.c.score).where(m.enrollments.c.id == 4)) == 52
        assert connection.scalar(select(func.count()).select_from(m.grade_archives)) == 1


@pytest.mark.parametrize("score", [-1, 100.01, "NaN", "Infinity", 70.123])
def test_grade_numeric_validation(client, score):
    aid = enrolled(client)
    d.login(client, "teacher01")
    assert grade(client, aid, score).status_code == 400


def test_grade_hundred_and_reason_validation(client):
    aid = enrolled(client)
    d.login(client, "teacher01")
    assert grade(client, aid, 100, reason="  ").status_code == 422
    assert grade(client, aid, 100).json()["score"] == 100
    d.login(client, "admin")
    assert archive(client, aid, confirm=False).status_code == 400
    assert archive(client, aid, confirm=1).status_code == 400
    assert archive(client, aid, comment="  ").status_code == 422
    assert archive(client, aid).status_code == 200


@pytest.mark.parametrize("user", ["20240002", "teacher02", "dept02"])
def test_result_scope(client, user):
    aid = enrolled(client)
    d.login(client, user)
    assert client.get(f"/api/v1/retake-results/{aid}").status_code == 403
    assert client.get("/api/v1/retake-results").json()["total"] == 0
    assert grade(client, aid).status_code == 403


@pytest.mark.parametrize("user", ["20240001", "dept01", "admin"])
def test_only_assigned_teacher_records(client, user):
    aid = enrolled(client)
    d.login(client, user)
    assert grade(client, aid).status_code == 403


def test_archive_role_stage_csrf_and_scoped_filter(client):
    aid = enrolled(client)
    d.login(client, "admin")
    assert archive(client, aid).status_code == 409
    d.login(client, "teacher01")
    assert client.post(f"/api/v1/retake-results/{aid}/grades", json={}).status_code == 403
    assert grade(client, aid).status_code == 200
    assert archive(client, aid).status_code == 403
    d.login(client, "dept01")
    assert result(client, aid)["score"] == 75
    assert archive(client, aid).status_code == 403
    assert client.get("/api/v1/retake-results?classId=999999").json()["total"] == 0
    assert client.get("/api/v1/retake-results?status=GRADED&size=1").json()["total"] == 1


@pytest.mark.parametrize("operation", ["grade", "archive"])
def test_grade_operations_roll_back_with_notices(client, system, monkeypatch, operation):
    aid = enrolled(client)
    d.login(client, "teacher01")
    if operation == "archive":
        assert grade(client, aid).status_code == 200
        d.login(client, "admin")

    def fail(*args, **kwargs):
        raise RuntimeError("simulated notice failure")

    monkeypatch.setattr(outcome_service.rr, "notify", fail)
    with pytest.raises(RuntimeError, match="simulated"):
        (grade if operation == "grade" else archive)(client, aid)
    with transaction(system[1]) as connection:
        if operation == "grade":
            assert connection.scalar(select(func.count()).select_from(m.retake_grades)) == 0
            assert connection.scalar(select(func.count()).select_from(m.grade_revisions)) == 0
        assert connection.scalar(select(func.count()).select_from(m.grade_archives)) == 0
        assert connection.scalar(select(m.retakes.c.status).where(m.retakes.c.id == aid)) == (
            "ENROLLED" if operation == "grade" else "GRADED"
        )


def test_two_teachers_sessions_cannot_overwrite_same_version(client, system):
    aid = enrolled(client)
    barrier = Barrier(2)

    def run(score):
        with TestClient(system[0]) as other:
            d.login(other, "teacher01")
            barrier.wait(timeout=15)
            return grade(other, aid, score).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(run, [71, 82]))
    assert sorted(outcomes) == [200, 409]
    d.login(client, "teacher01")
    data = result(client, aid)
    assert data["version"] == 1 and len(data["revisions"]) == 1


def test_archive_racing_correction_confirms_only_seen_version(client, system):
    aid = enrolled(client)
    d.login(client, "teacher01")
    assert grade(client, aid).status_code == 200
    barrier = Barrier(2)

    def run(user):
        with TestClient(system[0]) as other:
            d.login(other, user)
            barrier.wait(timeout=15)
            return (
                archive(other, aid) if user == "admin" else grade(other, aid, 88, 1)
            ).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(run, ["teacher01", "admin"]))
    assert sorted(outcomes) == [200, 409]
    d.login(client, "admin")
    data = result(client, aid)
    if data["archive"]:
        assert data["archive"]["score"] == 75 and data["archive"]["gradeVersion"] == 1
    else:
        assert data["score"] == 88 and data["version"] == 2


def test_concurrent_scheduling_keeps_one_occupancy(client, system):
    first = approved_exam(client)
    second = approved_exam(client, enrollment=2)
    start = exam_body()["startsAt"]
    barrier = Barrier(2)

    def run(aid):
        with TestClient(system[0]) as other:
            d.login(other, "admin")
            barrier.wait(timeout=15)
            return arrange(other, aid, startsAt=start).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(run, [first, second]))
    assert sorted(outcomes) == [200, 409]


def test_outcome_endpoints_require_auth_and_validate_filters(client):
    for path in (
        "deferral-arrangements",
        "retake-results",
        "deferral-arrangements/1",
        "retake-results/1",
    ):
        assert client.get(f"/api/v1/{path}").status_code == 401
    d.login(client, "admin")
    assert client.get("/api/v1/retake-results?size=101").status_code == 400
    assert client.get("/api/v1/deferral-arrangements?status=REJECTED").status_code == 400
    assert client.get("/api/v1/retake-results/999999").status_code == 404
