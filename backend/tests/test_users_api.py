from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.models import AuditLog, Role, User
from tests.factories import log_in, make_user


@pytest.fixture
def admin(client, db):
    user = make_user(db, login="admin", role=Role.ADMIN)
    assert log_in(client, "admin").status_code == 200
    return user


def _second_client(client) -> TestClient:
    return TestClient(client.app, base_url="https://testserver")


def test_admin_creates_account_with_temporary_password(client, db, admin):
    response = client.post("/api/users", json={"login": "Nowy.Operator", "role": "operator"})

    assert response.status_code == 201
    body = response.json()
    assert body["login"] == "nowy.operator"
    assert body["role"] == "operator"
    assert len(body["temporary_password"]) >= 12

    newcomer = _second_client(client)
    first = newcomer.post(
        "/api/auth/login",
        json={"login": "nowy.operator", "password": body["temporary_password"]},
    )
    assert first.json() == {"next": "change_password"}


@pytest.mark.parametrize("role", [Role.OPERATOR, Role.REDAKTOR, Role.IOD])
def test_non_admin_cannot_manage_users(client, db, role):
    make_user(db, login="ktos", role=role)
    log_in(client, "ktos")

    assert client.post("/api/users", json={"login": "x-y-z", "role": "operator"}).status_code == 403
    assert client.get("/api/users").status_code == 403
    assert client.patch("/api/users/1", json={"role": "admin"}).status_code == 403
    assert client.post("/api/users/1/reset-2fa").status_code == 403
    assert client.post("/api/users/1/reset-password").status_code == 403


def test_unauthenticated_user_management_returns_401(client):
    assert client.get("/api/users").status_code == 401


def test_duplicate_login_is_rejected(client, db, admin):
    client.post("/api/users", json={"login": "jan", "role": "operator"})

    response = client.post("/api/users", json={"login": "JAN", "role": "redaktor"})

    assert response.status_code == 409
    assert response.json() == {"detail": "Login jest już zajęty"}


@pytest.mark.parametrize("login", ["ab", "jan kowalski", "x" * 65, "zażółć"])
def test_invalid_login_is_rejected(client, db, admin, login):
    assert client.post("/api/users", json={"login": login, "role": "operator"}).status_code == 422


def test_admin_lists_users(client, db, admin):
    make_user(db, login="jan", role=Role.REDAKTOR)

    response = client.get("/api/users")

    assert response.status_code == 200
    assert [(u["login"], u["role"], u["active"]) for u in response.json()] == [
        ("admin", "admin", True),
        ("jan", "redaktor", True),
    ]
    assert set(response.json()[0]) == {
        "id",
        "login",
        "role",
        "active",
        "totp_confirmed",
        "locked_until",
    }


def test_role_change_takes_effect_in_existing_session(client, db, frozen_clock, admin):
    editor = make_user(db, login="redaktor", role=Role.REDAKTOR)
    editor_client = _second_client(client)
    frozen_clock.advance(timedelta(seconds=30))
    assert log_in(editor_client, "redaktor").status_code == 200

    response = client.patch(f"/api/users/{editor.id}", json={"role": "operator"})

    assert response.status_code == 200
    assert response.json()["role"] == "operator"
    assert editor_client.get("/api/auth/me").status_code == 401


def test_deactivated_user_session_is_rejected(client, db, frozen_clock, admin):
    user = make_user(db, login="jan", role=Role.OPERATOR)
    user_client = _second_client(client)
    frozen_clock.advance(timedelta(seconds=30))
    log_in(user_client, "jan")

    client.patch(f"/api/users/{user.id}", json={"active": False})

    assert user_client.get("/api/auth/me").status_code == 401


def test_admin_cannot_demote_or_deactivate_self(client, db, admin):
    for change in ({"role": "operator"}, {"active": False}):
        response = client.patch(f"/api/users/{admin.id}", json=change)
        assert response.status_code == 409
        assert response.json() == {
            "detail": "Nie można zmienić własnej roli ani zablokować własnego konta"
        }


def test_patch_unknown_user_returns_404(client, db, admin):
    assert client.patch("/api/users/999", json={"active": False}).status_code == 404


def test_reset_2fa_forces_totp_setup_on_next_login(client, db, admin):
    user = make_user(db, login="jan", role=Role.OPERATOR)

    assert client.post(f"/api/users/{user.id}/reset-2fa").status_code == 200

    other = _second_client(client)
    response = other.post(
        "/api/auth/login", json={"login": "jan", "password": "poprawne-haslo-123"}
    )
    assert response.json() == {"next": "setup_totp"}


def test_reset_password_forces_change_on_next_login(client, db, admin):
    user = make_user(db, login="jan", role=Role.OPERATOR)

    response = client.post(f"/api/users/{user.id}/reset-password")

    assert response.status_code == 200
    other = _second_client(client)
    login = other.post(
        "/api/auth/login",
        json={"login": "jan", "password": response.json()["temporary_password"]},
    )
    assert login.json() == {"next": "change_password"}


def test_user_management_is_audited(client, db, admin):
    created = client.post("/api/users", json={"login": "jan", "role": "operator"}).json()
    client.patch(f"/api/users/{created['id']}", json={"role": "redaktor"})
    client.post(f"/api/users/{created['id']}/reset-2fa")

    entries = db.scalars(
        select(AuditLog).where(AuditLog.action.like("user.%")).order_by(AuditLog.id)
    ).all()

    assert [(e.action, e.user_id, e.object_type, e.object_id) for e in entries] == [
        ("user.created", admin.id, "user", str(created["id"])),
        ("user.updated", admin.id, "user", str(created["id"])),
        ("user.totp_reset", admin.id, "user", str(created["id"])),
    ]
    assert entries[1].details == {"role": {"old": "operator", "new": "redaktor"}}
    assert all(created["temporary_password"] not in str(e.details) for e in entries)


def test_created_user_has_no_totp_and_must_change_password(client, db, admin):
    created = client.post("/api/users", json={"login": "jan", "role": "iod"}).json()

    user = db.get(User, created["id"])
    db.refresh(user)
    assert user.must_change_password is True
    assert user.totp_secret is None
    assert db.scalars(select(User.role).where(User.login == "jan")).one() == Role.IOD
