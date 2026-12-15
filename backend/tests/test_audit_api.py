import pytest

from app.audit import Action, record
from app.models import Role
from tests.factories import log_in, make_user


def _seed(db, count: int) -> None:
    for i in range(count):
        record(db, Action.USER_UPDATED, user_id=None, ip=None, object_type="user", object_id=i)
    db.commit()


@pytest.mark.parametrize("role", [Role.ADMIN, Role.IOD])
def test_admin_and_iod_can_read_audit_log(client, db, role):
    make_user(db, login="czytelnik", role=role)
    log_in(client, "czytelnik")

    response = client.get("/api/audit")

    assert response.status_code == 200
    assert response.json()["items"][0]["action"] == "auth.login_success"


@pytest.mark.parametrize("role", [Role.OPERATOR, Role.REDAKTOR])
def test_operator_and_redaktor_cannot_read_audit_log(client, db, role):
    make_user(db, login="ktos", role=role)
    log_in(client, "ktos")

    assert client.get("/api/audit").status_code == 403


def test_audit_log_is_newest_first_and_paginated(client, db):
    make_user(db, login="admin", role=Role.ADMIN)
    _seed(db, 5)
    log_in(client, "admin")

    page = client.get("/api/audit", params={"limit": 2, "offset": 1}).json()

    assert page["total"] == 6
    assert [item["object_id"] for item in page["items"]] == ["4", "3"]
    assert set(page["items"][0]) == {
        "id",
        "user_id",
        "user_login",
        "action",
        "object_type",
        "object_id",
        "details",
        "ip",
        "created_at",
    }


def test_audit_log_filters_by_action_and_user(client, db):
    admin = make_user(db, login="admin", role=Role.ADMIN)
    _seed(db, 3)
    log_in(client, "admin")

    by_action = client.get("/api/audit", params={"action": "auth.login_success"}).json()
    by_user = client.get("/api/audit", params={"user_id": admin.id}).json()

    assert by_action["total"] == 1
    assert [i["action"] for i in by_user["items"]] == ["auth.login_success"]


def test_audit_filters_by_login(client, db):
    admin = make_user(db, login="admin", role=Role.ADMIN)
    make_user(db, login="iod", role=Role.IOD)
    _seed(db, 2)
    record(db, Action.USER_CREATED, user_id=admin.id, ip=None, object_type="user", object_id=9)
    db.commit()
    log_in(client, "iod")

    page = client.get("/api/audit", params={"login": " Admin "}).json()
    nobody = client.get("/api/audit", params={"login": "nikt"}).json()

    assert page["total"] == 1
    assert page["items"][0]["user_login"] == "admin"
    assert nobody["total"] == 0


def test_audit_log_cannot_be_modified_via_api(client, db):
    make_user(db, login="admin", role=Role.ADMIN)
    log_in(client, "admin")

    assert client.delete("/api/audit").status_code == 405
    assert client.put("/api/audit", json={}).status_code == 405
    assert client.patch("/api/audit", json={}).status_code == 405


def test_limit_above_200_is_rejected(client, db):
    make_user(db, login="admin", role=Role.ADMIN)
    log_in(client, "admin")

    assert client.get("/api/audit", params={"limit": 201}).status_code == 422


def test_audit_entries_include_login(client, db):
    admin = make_user(db, login="admin", role=Role.ADMIN)
    _seed(db, 1)
    log_in(client, "admin")

    items = client.get("/api/audit").json()["items"]

    assert items[0]["user_id"] == admin.id and items[0]["user_login"] == "admin"
    assert items[1]["user_id"] is None and items[1]["user_login"] is None


def test_audit_filters_by_action_prefix(client, db):
    make_user(db, login="admin", role=Role.ADMIN)
    _seed(db, 2)
    log_in(client, "admin")

    page = client.get("/api/audit", params={"action": "user."}).json()

    assert page["total"] == 2
    assert {i["action"] for i in page["items"]} == {"user.updated"}


def test_audit_filters_by_date(client, db):
    from datetime import UTC, datetime

    from app.models import AuditLog

    make_user(db, login="admin", role=Role.ADMIN)
    for day in (1, 2, 3):
        db.add(
            AuditLog(
                action="user.updated",
                details={},
                object_id=str(day),
                created_at=datetime(2026, 11, day, 12, tzinfo=UTC),
            )
        )
    db.commit()
    log_in(client, "admin")

    page = client.get(
        "/api/audit",
        params={"from": "2026-11-02T00:00:00Z", "to": "2026-11-03T00:00:00Z"},
    ).json()

    assert [i["object_id"] for i in page["items"]] == ["2"]
