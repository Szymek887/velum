from datetime import timedelta

from sqlalchemy import select

from app.models import AuditLog, Role, User
from app.sessions import COOKIE_NAME
from tests.factories import PASSWORD, log_in, make_user, totp_code


def _login(client, login="jan", password=PASSWORD):
    return client.post("/api/auth/login", json={"login": login, "password": password})


def test_login_with_password_then_totp_grants_full_session(client, db):
    make_user(db, login="jan", role=Role.REDAKTOR)

    first = _login(client)
    assert first.status_code == 200
    assert first.json() == {"next": "totp"}
    assert client.get("/api/auth/me").status_code == 401

    second = client.post("/api/auth/totp", json={"code": totp_code()})
    assert second.status_code == 200
    assert second.json() == {"login": "jan", "role": "redaktor"}

    me = client.get("/api/auth/me")
    assert me.status_code == 200
    assert me.json()["login"] == "jan"


def test_login_is_case_insensitive(client, db):
    make_user(db, login="jan", role=Role.OPERATOR)

    assert _login(client, login="  JAN ").status_code == 200


def test_wrong_totp_is_rejected_then_correct_accepted(client, db):
    make_user(db, login="jan", role=Role.OPERATOR)
    _login(client)

    wrong = client.post("/api/auth/totp", json={"code": "000000"})
    assert wrong.status_code == 401
    assert wrong.json() == {"detail": "Nieprawidłowy kod"}

    assert client.post("/api/auth/totp", json={"code": totp_code()}).status_code == 200


def test_replayed_totp_code_is_rejected(client, db, frozen_clock):
    make_user(db, login="jan", role=Role.OPERATOR)
    code = totp_code()
    _login(client)
    assert client.post("/api/auth/totp", json={"code": code}).status_code == 200
    client.post("/api/auth/logout")

    _login(client)

    assert client.post("/api/auth/totp", json={"code": code}).status_code == 401


def test_password_session_token_is_replaced_after_totp(client, db):
    make_user(db, login="jan", role=Role.OPERATOR)
    _login(client)
    partial_token = client.cookies.get(COOKIE_NAME)

    client.post("/api/auth/totp", json={"code": totp_code()})

    assert client.cookies.get(COOKIE_NAME) != partial_token
    client.cookies.set(COOKIE_NAME, partial_token)
    assert client.get("/api/auth/me").status_code == 401


def test_unknown_login_and_wrong_password_return_same_response(client, db):
    make_user(db, login="jan", role=Role.OPERATOR)

    unknown = _login(client, login="nieznany")
    wrong = _login(client, password="bledne-haslo-123")

    assert unknown.status_code == wrong.status_code == 401
    assert unknown.json() == wrong.json() == {"detail": "Nieprawidłowy login lub hasło"}


def test_fifth_failed_attempt_locks_account_for_15_minutes(client, db, frozen_clock):
    make_user(db, login="jan", role=Role.OPERATOR)
    for _ in range(5):
        assert _login(client, password="bledne-haslo-123").status_code == 401

    locked = _login(client)
    unknown = _login(client, login="nieznany")
    # Zablokowane konto odpowiada jak nieznany login: odpowiedź nie zdradza istnienia konta.
    assert locked.status_code == unknown.status_code == 401
    assert locked.json() == unknown.json() == {"detail": "Nieprawidłowy login lub hasło"}

    frozen_clock.advance(timedelta(minutes=14, seconds=59))
    assert _login(client).status_code == 401
    frozen_clock.advance(timedelta(seconds=2))
    assert _login(client).status_code == 200


def test_failed_totp_attempts_count_towards_lockout(client, db, frozen_clock):
    user = make_user(db, login="jan", role=Role.OPERATOR)
    for _ in range(3):
        _login(client, password="bledne-haslo-123")
    _login(client)
    client.post("/api/auth/totp", json={"code": "000000"})
    client.post("/api/auth/totp", json={"code": "000001"})

    assert _login(client).status_code == 401
    assert db.get(User, user.id).locked_until is not None


def test_successful_login_resets_failed_attempts(client, db, frozen_clock):
    make_user(db, login="jan", role=Role.OPERATOR)
    for _ in range(4):
        _login(client, password="bledne-haslo-123")
    assert log_in(client, "jan").status_code == 200
    client.post("/api/auth/logout")
    frozen_clock.advance(timedelta(seconds=30))

    for _ in range(4):
        _login(client, password="bledne-haslo-123")

    assert _login(client).status_code == 200


def test_inactive_user_cannot_log_in(client, db):
    make_user(db, login="jan", role=Role.OPERATOR, active=False)

    response = _login(client)

    assert response.status_code == 401
    assert response.json() == {"detail": "Nieprawidłowy login lub hasło"}


def test_login_events_are_audited(client, db):
    user = make_user(db, login="jan", role=Role.OPERATOR)
    _login(client, password="bledne-haslo-123")
    log_in(client, "jan")

    entries = db.scalars(select(AuditLog).order_by(AuditLog.id)).all()

    assert [(e.action, e.user_id, e.ip) for e in entries] == [
        ("auth.login_failed", user.id, "testclient"),
        ("auth.login_success", user.id, "testclient"),
    ]


def test_unknown_login_is_not_stored_in_audit_details(client, db):
    _login(client, login="ktos-obcy")

    entry = db.scalars(select(AuditLog)).one()
    assert entry.user_id is None
    assert "ktos-obcy" not in str(entry.details)


def test_session_cookie_flags(client, db):
    make_user(db, login="jan", role=Role.OPERATOR)

    cookie = _login(client).headers["set-cookie"]

    assert "HttpOnly" in cookie
    assert "Secure" in cookie
    assert "SameSite=strict" in cookie
    assert "Path=/api" in cookie


def test_logout_ends_session(client, db):
    make_user(db, login="jan", role=Role.OPERATOR)
    log_in(client, "jan")
    token = client.cookies.get(COOKIE_NAME)

    assert client.post("/api/auth/logout").status_code == 204

    client.cookies.set(COOKIE_NAME, token)
    assert client.get("/api/auth/me").status_code == 401
    assert db.scalars(select(AuditLog.action).order_by(AuditLog.id.desc())).first() == "auth.logout"


def test_login_attempts_on_locked_account_are_audited(client, db, frozen_clock):
    user = make_user(db, login="jan", role=Role.OPERATOR)
    for _ in range(5):
        _login(client, password="bledne-haslo-123")

    _login(client)

    last = db.scalars(select(AuditLog).order_by(AuditLog.id.desc())).first()
    assert (last.action, last.user_id, last.details) == (
        "auth.login_failed",
        user.id,
        {"reason": "locked"},
    )
