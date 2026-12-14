from dataclasses import replace

from fastapi.testclient import TestClient

from app import models as m
from app.database import transaction
from app.main import create_app
from app.security import utcnow
from tests.test_retake import create_application as create_retake
from tests.test_workflow import create, login, submit


def test_application_queries_and_workspace_counts_follow_role(client):
    assert client.get("/api/v1/workspace/overview").status_code == 401
    login(client)
    deferral_id = create(client)
    retake_id = create_retake(client)

    login(client, "20240003")
    assert submit(client, enrollment=6).status_code == 201

    def list_ids(resource, **params):
        response = client.get(f"/api/v1/{resource}", params=params)
        assert response.status_code == 200, response.text
        return [item["id"] for item in response.json()["items"]]

    login(client, "dept01")
    assert list_ids("deferrals", q="cs201", status="TEACHER_REVIEW") == [deferral_id]
    assert list_ids("deferrals", q=f"#{deferral_id}") == [deferral_id]
    assert list_ids("deferrals", q="20240003") == []
    assert list_ids("deferrals", q="%") == []
    assert list_ids("retakes", q="高同学", status="DEPARTMENT_REVIEW", pendingOnly=True) == [
        retake_id
    ]
    assert list_ids("retakes", q="20240001", status="APPROVED") == []
    overview = client.get("/api/v1/workspace/overview").json()
    assert (overview["deferralTotal"], overview["deferralPending"]) == (1, 0)
    assert (overview["retakeTotal"], overview["retakePending"]) == (1, 1)

    login(client, "teacher01")
    assert client.get("/api/v1/workspace/overview").json()["deferralPending"] == 2
    login(client, "dept02")
    assert list_ids("retakes", q=f"#{retake_id}") == []
    assert client.get("/api/v1/workspace/overview").json()["retakeTotal"] == 0


def test_unread_count_covers_all_pages_and_notice_filters_are_private(client, system):
    with transaction(system[1], write=True) as connection:
        connection.execute(
            m.notifications.insert(),
            [
                {
                    "recipient_id": 1 if i < 106 else 2,
                    "title": f"通知 {i}",
                    "content": "工作台分页测试",
                    "category": "ALERT" if i < 103 else "NORMAL",
                    "is_read": i in (0, 1),
                    "created_at": utcnow(),
                }
                for i in range(107)
            ],
        )

    login(client)
    assert client.get("/api/v1/workspace/overview").json()["unread"] == 104
    response = client.get(
        "/api/v1/notifications",
        params={
            "category": "ALERT",
            "unreadOnly": True,
            "page": 2,
            "size": 100,
        },
    )
    assert response.status_code == 200, response.text
    page = response.json()
    assert page["total"] == 101
    assert len(page["items"]) == 1
    assert not page["items"][0]["isRead"]
    login(client, "20240002")
    assert client.get("/api/v1/workspace/overview").json()["unread"] == 1


def test_login_options_only_expose_demo_mode(client, system):
    assert client.get("/api/v1/auth/options").json() == {"demoMode": True}
    _, engine, settings = system
    app = create_app(replace(settings, demo_mode=False), engine=engine)
    with TestClient(app) as configured:
        assert configured.get("/api/v1/auth/options").json() == {"demoMode": False}
