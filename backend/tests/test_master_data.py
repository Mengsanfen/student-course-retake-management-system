import io
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from xml.etree import ElementTree as ET
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event, func, select

from app import models as m
from app.database import transaction
from tests import test_outcomes as o
from tests import test_retake as r
from tests import test_workflow as d

BASE = "/api/v1/admin/"
NS = {"s": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}


def create(client, resource, **values):
    return client.post(
        BASE + resource,
        json={"reason": "创建虚构验收资料", "isEnabled": True, **values},
        headers=d.csrf(client),
    )


def edit(client, resource, row, **values):
    return client.put(
        BASE + resource + f"/{row['id']}",
        json={
            k: v
            for k, v in {
                **row,
                "expectedVersion": row["version"],
                "reason": "修改虚构验收资料",
                **values,
            }.items()
            if k not in {"id", "version"}
        },
        headers=d.csrf(client),
    )


def account(client, **values):
    result = create(
        client,
        "users",
        username="newstudent",
        displayName="测试同学",
        departmentId=1,
        role="STUDENT",
        password="Initial@2026",
        **values,
    )
    assert result.status_code == 201, result.text
    return result.json()


@pytest.mark.parametrize("user", ["20240001", "teacher01", "dept01"])
def test_master_school_only_and_xlsx_access(client, user):
    d.login(client, user)
    for resource in ["users", "departments", "courses", "terms", "master-audits"]:
        assert client.get(BASE + resource).status_code == 403
    assert create(client, "departments", name="测试学院").status_code == 403
    result = client.get("/api/v1/statistics/export.xlsx")
    assert result.status_code == (200 if user == "dept01" else 403)


@pytest.mark.parametrize(
    "resource,values,changes",
    [
        ("departments", {"name": "新设学院"}, {"name": "更名学院"}),
        ("courses", {"name": "测试课程", "code": "T100", "credits": "2.5"}, {"credits": "3.0"}),
        ("terms", {"name": "测试学期", "weekCount": 18}, {"weekCount": 20}),
    ],
)
def test_master_create_update_disable_reactivate_and_audit(client, resource, values, changes):
    d.login(client, "admin")
    response = create(client, resource, **values)
    assert response.status_code == 201, response.text
    row = response.json()
    assert row["version"] == 1 and row["isEnabled"]
    updated = edit(client, resource, row, **changes)
    assert updated.status_code == 200, updated.text
    assert updated.json()["version"] == 2
    assert edit(client, resource, row, **changes).status_code == 409
    disabled = edit(client, resource, updated.json(), isEnabled=False)
    assert disabled.status_code == 200
    assert disabled.json()["isEnabled"] is False
    enabled = edit(client, resource, disabled.json(), isEnabled=True)
    assert enabled.status_code == 200
    assert edit(client, resource, enabled.json()).status_code == 409
    audit = client.get(BASE + "master-audits").json()
    assert audit["total"] == 4 and audit["items"][0]["afterValues"]["version"] == 4
    assert audit["items"][-1]["beforeValues"] is None
    assert (
        client.delete(BASE + resource + f"/{row['id']}", headers=d.csrf(client)).status_code == 405
    )


def test_user_disable_revokes_session_and_enable_preserves_password(client, system):
    d.login(client, "admin")
    row = account(client)
    assert "password" not in str(row).lower()
    with TestClient(system[0]) as other:
        d.login(other, "newstudent", "Initial@2026")
        assert other.get("/api/v1/auth/me").status_code == 200
        response = edit(client, "users", row, isEnabled=False)
        assert response.status_code == 200
        assert other.get("/api/v1/auth/me").status_code == 401
        denied = other.post(
            "/api/v1/auth/login",
            data={"username": "newstudent", "password": "Initial@2026"},
            headers=d.csrf(other),
        )
        assert denied.status_code == 401
        enabled = edit(client, "users", response.json(), isEnabled=True)
        assert enabled.status_code == 200
        d.login(other, "newstudent", "Initial@2026")


def test_password_reset_revokes_sessions_and_never_records_secrets(client, system):
    d.login(client, "admin")
    row = account(client)
    with TestClient(system[0]) as other:
        d.login(other, "newstudent", "Initial@2026")
        response = client.post(
            BASE + f"users/{row['id']}/password",
            json={"expectedVersion": 1, "reason": "用户申请重置", "password": "Changed@2026"},
            headers=d.csrf(client),
        )
        assert response.status_code == 200, response.text
        assert response.json()["version"] == 2
        assert other.get("/api/v1/auth/me").status_code == 401
        denied = other.post(
            "/api/v1/auth/login",
            data={"username": "newstudent", "password": "Initial@2026"},
            headers=d.csrf(other),
        )
        assert denied.status_code == 401
        d.login(other, "newstudent", "Changed@2026")
    payload = client.get(BASE + "master-audits").text + client.get(BASE + "users").text
    for secret in ("Changed@2026", "Initial@2026", "passwordHash", "password_hash", "$2b$"):
        assert secret not in payload
    assert "RESET_PASSWORD" in payload


@pytest.mark.parametrize(
    "changes", [{"role": "TEACHER"}, {"departmentId": 2}, {"username": "someoneelse"}]
)
def test_user_identity_is_fixed(client, changes):
    d.login(client, "admin")
    row = account(client)
    assert edit(client, "users", row, **changes).status_code == 422


def test_self_last_admin_and_referenced_data_guards(client):
    d.login(client, "admin")
    users = client.get(BASE + "users").json()["items"]
    admin = next(x for x in users if x["username"] == "admin")
    teacher = next(x for x in users if x["username"] == "teacher01")
    dept = next(x for x in users if x["username"] == "dept01")
    assert edit(client, "users", admin, isEnabled=False).status_code == 422
    assert edit(client, "users", teacher, isEnabled=False).status_code == 422
    assert edit(client, "users", dept, isEnabled=False).status_code == 422
    department = client.get(BASE + "departments").json()["items"][0]
    assert edit(client, "departments", department, isEnabled=False).status_code == 422
    course = client.get(BASE + "courses").json()["items"][0]
    assert edit(client, "courses", course, credits="1.0").status_code == 422
    assert edit(client, "courses", course, code="OTHER").status_code == 422
    term = client.get(BASE + "terms").json()["items"][0]
    assert edit(client, "terms", term, name="不可直接改名").status_code == 422
    assert edit(client, "terms", term, weekCount=1).status_code == 422


def test_pending_student_cannot_be_disabled(client):
    d.login(client)
    d.create(client)
    d.login(client, "admin")
    row = next(x for x in client.get(BASE + "users").json()["items"] if x["id"] == 1)
    assert edit(client, "users", row, isEnabled=False).status_code == 422


def test_disabled_course_term_block_new_application_and_class_not_history(client):
    d.login(client, "admin")
    course = next(x for x in client.get(BASE + "courses").json()["items"] if x["id"] == 4)
    assert edit(client, "courses", course, isEnabled=False).status_code == 200
    d.login(client)
    assert client.get("/api/v1/retake-meta").json()["eligibleCourses"] == []
    d.login(client, "admin")
    term = client.get(BASE + "terms").json()["items"][0]
    assert edit(client, "terms", term, isEnabled=False).status_code == 200
    assert client.get("/api/v1/retake-meta").json()["terms"] == []
    assert all(x["id"] != 4 for x in client.get("/api/v1/retake-meta").json()["courses"])
    d.login(client)
    assert len(client.get("/api/v1/courses").json()) == 4
    assert (
        client.post(
            "/api/v1/retakes",
            json={"enrollmentId": 4, "termId": term["id"], "reason": "申请重修以完成课程学习要求"},
            headers=d.csrf(client),
        ).status_code
        == 422
    )


@pytest.mark.parametrize(
    "resource,values",
    [
        ("departments", {"name": "  "}),
        ("courses", {"name": "测试课", "code": "ABC", "credits": "2.55"}),
        ("terms", {"name": "测试学期", "weekCount": 31}),
        (
            "users",
            {
                "username": "test",
                "displayName": "测试",
                "role": "ROOT",
                "departmentId": 1,
                "password": "Demo@2026",
            },
        ),
        (
            "users",
            {
                "username": "test",
                "displayName": "测试",
                "role": "STUDENT",
                "departmentId": 1,
                "password": "short",
            },
        ),
    ],
)
def test_master_input_validation(client, resource, values):
    d.login(client, "admin")
    assert create(client, resource, **values).status_code == 400


def test_duplicate_csrf_and_literal_search(client):
    d.login(client, "admin")
    assert create(client, "departments", name="同名学院").status_code == 201
    assert create(client, "departments", name="同名学院").status_code == 409
    assert (
        client.post(
            BASE + "departments", json={"name": "其他学院", "reason": "新增学院", "isEnabled": True}
        ).status_code
        == 403
    )
    assert client.get(BASE + "departments?keyword=%25").json()["total"] == 0
    assert client.get(BASE + "departments?size=101").status_code == 400


def test_audit_failure_rolls_back_master_write(client, system):
    d.login(client, "admin")
    engine = system[1]

    def fail(connection, cursor, statement, parameters, context, many):
        if statement.startswith("INSERT INTO master_data_audits"):
            raise RuntimeError("simulated evidence failure")

    event.listen(engine, "before_cursor_execute", fail)
    try:
        with pytest.raises(RuntimeError, match="evidence failure"):
            create(client, "departments", name="事务回滚学院")
    finally:
        event.remove(engine, "before_cursor_execute", fail)
    assert client.get(BASE + "departments?keyword=事务回滚学院").json()["total"] == 0


def test_concurrent_versions_only_one_edit_survives(system):
    app = system[0]
    with TestClient(app) as admin:
        d.login(admin, "admin")
        row = create(admin, "departments", name="竞争版本学院").json()
    barrier = Barrier(2)

    def worker(index):
        with TestClient(app) as session:
            d.login(session, "admin")
            d.csrf(session)
            barrier.wait()
            return edit(session, "departments", row, name=f"竞争版本学院{index}").status_code

    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(worker, [1, 2])) == [200, 409]
    with transaction(system[1]) as connection:
        assert connection.scalar(select(func.count()).select_from(m.master_audits)) == 2


def test_teacher_disable_and_class_creation_cannot_both_succeed(system):
    app = system[0]
    with TestClient(app) as client:
        d.login(client, "admin")
        response = create(
            client,
            "users",
            username="newteacher",
            displayName="测试教师",
            departmentId=1,
            role="TEACHER",
            password="Initial@2026",
        )
        assert response.status_code == 201
        teacher = response.json()
        body = r.class_body(client, teacherId=teacher["id"])
    barrier = Barrier(2)

    def worker(disable):
        with TestClient(app) as client:
            d.login(client, "admin")
            headers = d.csrf(client)
            barrier.wait()
            if disable:
                return edit(client, "users", teacher, isEnabled=False).status_code
            return client.post("/api/v1/retake-classes", json=body, headers=headers).status_code

    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(worker, [True, False]))
    assert results in ([200, 422], [422, 201])


def workbook_values(content, number=1):
    with ZipFile(io.BytesIO(content)) as archive:
        assert archive.testzip() is None
        root = ET.fromstring(archive.read(f"xl/worksheets/sheet{number}.xml"))
        assert root.findall(".//s:f", NS) == []
        return {
            node.get("r"): (
                node.get("t"),
                node.findtext("s:is/s:t", None, NS)
                if node.get("t") == "inlineStr"
                else node.findtext("s:v", None, NS),
            )
            for node in root.findall(".//s:c", NS)
        }, archive.namelist()


def test_xlsx_matches_archived_statistics_and_keeps_numbers(client):
    aid = o.enrolled(client)
    d.login(client, "teacher01")
    assert o.grade(client, aid, 0).status_code == 200
    d.login(client, "admin")
    assert o.archive(client, aid).status_code == 200
    response = client.get("/api/v1/statistics/export.xlsx?dimension=course")
    assert response.status_code == 200 and response.content.startswith(b"PK")
    assert "spreadsheetml.sheet" in response.headers["content-type"]
    assert "no-store" in response.headers["cache-control"]
    cells, paths = workbook_values(response.content)
    assert "xl/worksheets/sheet2.xml" in paths
    assert cells["B5"] == ("inlineStr", "合计")
    assert cells["I5"] == (None, "1")
    assert cells["K5"] == (None, "0.0") and cells["L5"] == (None, "0.0")
    report = client.get("/api/v1/statistics?dimension=course").json()
    assert int(cells["E5"][1]) == report["total"]["retakes"]
    basis, _ = workbook_values(response.content, 2)
    assert any("分数仅取" in str(v) for v in basis.values())


def test_xlsx_empty_scope_and_literal_formula_strings(client, system):
    d.login(client, "admin")
    response = client.get("/api/v1/statistics/export.xlsx?createdFrom=2099-01-01T00:00:00Z")
    cells, _ = workbook_values(response.content)
    assert (
        cells["I5"] == (None, "0") and cells["K5"] == (None, None) and cells["L5"] == (None, None)
    )
    from app.schemas import Actor
    from app.statistics_service import report
    from app.xlsx_export import export_xlsx

    actor = Actor(
        id=31,
        username="admin",
        displayName="教务",
        role="SCHOOL_ADMIN",
        departmentId=1,
        departmentName="学院",
    )
    data = report(system[1], actor)
    data["scope"] = '=HYPERLINK("https://example.com")\x01'
    cells, _ = workbook_values(export_xlsx(data))
    assert cells["A5"] == ("inlineStr", '=HYPERLINK("https://example.com")')
    data["scope"] = "长名称" * 33
    with ZipFile(io.BytesIO(export_xlsx(data))) as archive:
        root = ET.fromstring(archive.read("xl/worksheets/sheet1.xml"))
        assert float(root.find("s:sheetData/s:row[@r='5']", NS).get("ht")) > 100
    d.login(client, "dept01")
    assert client.get("/api/v1/statistics/export.xlsx?departmentId=2").status_code == 403
