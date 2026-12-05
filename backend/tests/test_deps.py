from typing import Annotated

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from app.db import get_db
from app.deps import get_session_store, require_roles
from app.models import Role, User
from app.sessions import COOKIE_NAME, SessionStore, Stage


@pytest.fixture
def store(redis_client):
    return SessionStore(redis_client)


@pytest.fixture
def client(db, store):
    app = FastAPI()

    @app.get("/api/admin-only")
    def admin_only(user: Annotated[User, Depends(require_roles(Role.ADMIN))]) -> dict:
        return {"login": user.login}

    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_session_store] = lambda: store
    return TestClient(app, base_url="https://testserver")


def _user(db, role: Role, active: bool = True) -> User:
    user = User(login=f"u-{role.value}", password_hash="x", role=role, active=active)
    db.add(user)
    db.commit()
    return user


def _get(client, token: str | None):
    if token is not None:
        client.cookies.set(COOKIE_NAME, token, domain="testserver", path="/api")
    return client.get("/api/admin-only")


def test_missing_session_returns_401(client):
    response = _get(client, None)

    assert response.status_code == 401
    assert response.json() == {"detail": "Wymagane zalogowanie"}


def test_partial_session_returns_401(client, db, store):
    user = _user(db, Role.ADMIN)

    assert _get(client, store.create(user.id, Stage.TOTP)).status_code == 401


def test_wrong_role_returns_403(client, db, store):
    user = _user(db, Role.OPERATOR)

    response = _get(client, store.create(user.id, Stage.FULL))

    assert response.status_code == 403
    assert response.json() == {"detail": "Brak uprawnień"}


def test_matching_role_returns_200(client, db, store):
    user = _user(db, Role.ADMIN)

    response = _get(client, store.create(user.id, Stage.FULL))

    assert response.status_code == 200
    assert response.json() == {"login": "u-admin"}


def test_inactive_user_session_is_rejected_and_destroyed(client, db, store):
    user = _user(db, Role.ADMIN, active=False)
    token = store.create(user.id, Stage.FULL)

    assert _get(client, token).status_code == 401
    assert store.get(token) is None
