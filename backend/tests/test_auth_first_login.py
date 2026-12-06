import pyotp
from sqlalchemy import select

from app.models import AuditLog, Role, User
from tests.factories import PASSWORD, log_in, make_user

NEW_PASSWORD = "nowe-bezpieczne-haslo"


def _first_login_user(db):
    return make_user(
        db, login="nowy", role=Role.OPERATOR, totp_secret=None, must_change_password=True
    )


def _login(client, password=PASSWORD):
    return client.post("/api/auth/login", json={"login": "nowy", "password": password})


def _change_password(client, current=PASSWORD, new=NEW_PASSWORD):
    return client.post(
        "/api/auth/password", json={"current_password": current, "new_password": new}
    )


def test_first_login_requires_password_change_and_totp_setup(client, db):
    _first_login_user(db)

    assert _login(client).json() == {"next": "change_password"}
    assert client.get("/api/auth/me").status_code == 401

    changed = _change_password(client)
    assert changed.status_code == 200
    assert changed.json() == {"next": "setup_totp"}
    assert client.get("/api/auth/me").status_code == 401

    setup = client.post("/api/auth/totp/setup")
    assert setup.status_code == 200
    assert setup.json()["otpauth_uri"].startswith("otpauth://totp/Velum:nowy?")

    code = pyotp.TOTP(setup.json()["secret"]).now()
    confirmed = client.post("/api/auth/totp/confirm", json={"code": code})
    assert confirmed.status_code == 200
    assert confirmed.json() == {"login": "nowy", "role": "operator"}
    assert client.get("/api/auth/me").status_code == 200

    actions = db.scalars(select(AuditLog.action).order_by(AuditLog.id)).all()
    assert actions == ["auth.password_changed", "auth.totp_configured", "auth.login_success"]


def test_totp_setup_refused_before_password_change(client, db):
    _first_login_user(db)
    _login(client)

    response = client.post("/api/auth/totp/setup")

    assert response.status_code == 409
    assert response.json() == {"detail": "Najpierw zmień hasło"}


def test_wrong_confirmation_code_is_rejected(client, db):
    _first_login_user(db)
    _login(client)
    _change_password(client)
    client.post("/api/auth/totp/setup")

    assert client.post("/api/auth/totp/confirm", json={"code": "000000"}).status_code == 401
    assert client.get("/api/auth/me").status_code == 401


def test_new_password_too_short_is_rejected(client, db):
    _first_login_user(db)
    _login(client)

    response = _change_password(client, new="krotkie")

    assert response.status_code == 422
    assert response.json() == {"detail": "Hasło musi mieć od 12 do 128 znaków"}


def test_new_password_must_differ_from_current(client, db):
    _first_login_user(db)
    _login(client)

    response = _change_password(client, new=PASSWORD)

    assert response.status_code == 422
    assert response.json() == {"detail": "Nowe hasło musi różnić się od obecnego"}


def test_wrong_current_password_is_rejected(client, db):
    _first_login_user(db)
    _login(client)

    assert _change_password(client, current="bledne-haslo-123").status_code == 401


def test_setup_endpoints_require_setup_session(client, db):
    make_user(db, login="jan", role=Role.OPERATOR)

    assert client.post("/api/auth/totp/setup").status_code == 401
    log_in(client, "jan")
    assert client.post("/api/auth/totp/setup").status_code == 401
    assert _change_password(client).status_code == 401


def test_password_change_with_existing_totp_continues_with_code(client, db):
    make_user(db, login="nowy", role=Role.OPERATOR, must_change_password=True)
    _login(client)

    assert _change_password(client).json() == {"next": "totp"}
    assert client.post("/api/auth/totp/setup").status_code == 401


def test_totp_secret_is_stored_encrypted(client, db):
    _first_login_user(db)
    _login(client)
    _change_password(client)
    secret = client.post("/api/auth/totp/setup").json()["secret"]

    db.expire_all()
    stored = db.scalars(select(User.totp_secret).where(User.login == "nowy")).one()
    assert secret.encode() not in stored


def test_password_change_ends_other_setup_sessions(client, db):
    from fastapi.testclient import TestClient

    _first_login_user(db)
    attacker = TestClient(client.app, base_url="https://testserver")
    attacker.post("/api/auth/login", json={"login": "nowy", "password": PASSWORD})
    _login(client)

    _change_password(client)

    assert attacker.post("/api/auth/totp/setup").status_code == 401
    assert client.post("/api/auth/totp/setup").status_code == 200


def test_totp_confirmation_ends_other_sessions(client, db):
    from fastapi.testclient import TestClient

    _first_login_user(db)
    _login(client)
    _change_password(client)
    other = TestClient(client.app, base_url="https://testserver")
    other.post("/api/auth/login", json={"login": "nowy", "password": NEW_PASSWORD})
    secret = client.post("/api/auth/totp/setup").json()["secret"]

    client.post("/api/auth/totp/confirm", json={"code": pyotp.TOTP(secret).now()})

    assert other.post("/api/auth/totp/setup").status_code == 401
