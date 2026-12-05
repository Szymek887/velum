"""Logowanie dwuetapowe: hasło, potem kod TOTP (WF-01, NF-11)."""

from datetime import timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import audit, clock
from app.audit import Action
from app.db import get_db
from app.deps import NOT_AUTHENTICATED, client_ip, current_session, current_user, get_session_store
from app.models import User
from app.security import fields, passwords, totp
from app.sessions import COOKIE_NAME, SessionData, SessionStore, Stage

router = APIRouter(prefix="/api/auth", tags=["auth"])

LOCKOUT_THRESHOLD = 5
LOCKOUT_DURATION = timedelta(minutes=15)
INVALID_CREDENTIALS = "Nieprawidłowy login lub hasło"
INVALID_CODE = "Nieprawidłowy kod"

NextStep = Literal["change_password", "setup_totp", "totp"]
DbSession = Annotated[Session, Depends(get_db)]
Store = Annotated[SessionStore, Depends(get_session_store)]
Auth = Annotated[tuple[str, SessionData], Depends(current_session)]


class LoginRequest(BaseModel):
    login: str = Field(max_length=64)
    password: str = Field(max_length=128)


class CodeRequest(BaseModel):
    code: str = Field(max_length=16)


def next_step(user: User) -> NextStep:
    if user.must_change_password:
        return "change_password"
    if not user.totp_confirmed:
        return "setup_totp"
    return "totp"


def set_session_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        COOKIE_NAME, token, httponly=True, secure=True, samesite="strict", path="/api"
    )


def is_locked(user: User) -> bool:
    return user.locked_until is not None and user.locked_until > clock.utcnow()


def locked_response(user: User) -> JSONResponse:
    assert user.locked_until is not None
    return JSONResponse(
        status_code=status.HTTP_423_LOCKED,
        content={"detail": "Konto zablokowane", "locked_until": user.locked_until.isoformat()},
    )


def lock_user_row(db: Session, user_id: int) -> User | None:
    """Wczytuje użytkownika z blokadą wiersza, żeby równoległe próby nie ominęły limitu."""
    return db.scalars(select(User).where(User.id == user_id).with_for_update()).one_or_none()


def register_failure(db: Session, user: User, ip: str | None) -> None:
    """Liczy nieudaną próbę (hasło lub kod); piąta z rzędu blokuje konto (WF-01)."""
    user.failed_attempts += 1
    audit.record(db, Action.LOGIN_FAILED, user_id=user.id, ip=ip)
    if user.failed_attempts >= LOCKOUT_THRESHOLD:
        user.failed_attempts = 0
        user.locked_until = clock.utcnow() + LOCKOUT_DURATION
        audit.record(db, Action.ACCOUNT_LOCKED, user_id=user.id, ip=ip)
    db.commit()


def complete_login(
    db: Session,
    store: SessionStore,
    response: Response,
    user: User,
    old_token: str,
    ip: str | None,
    *,
    end_other_sessions: bool = False,
) -> dict[str, str]:
    """Zamyka logowanie: nowy token pełnej sesji (ochrona przed fiksacją sesji)."""
    user.failed_attempts = 0
    audit.record(db, Action.LOGIN_SUCCESS, user_id=user.id, ip=ip)
    db.commit()
    if end_other_sessions:
        store.destroy_all_for_user(user.id)
    else:
        store.destroy(old_token)
    set_session_cookie(response, store.create(user.id, Stage.FULL))
    return {"login": user.login, "role": user.role.value}


@router.post("/login")
def login(
    body: LoginRequest, request: Request, response: Response, db: DbSession, store: Store
) -> dict[str, NextStep]:
    ip = client_ip(request)
    user = db.scalars(
        select(User).where(User.login == body.login.strip().lower()).with_for_update()
    ).one_or_none()
    if user is None:
        # Ten sam koszt i odpowiedź co przy złym haśle: odpowiedź nie zdradza istnienia konta.
        passwords.verify_password(passwords.DUMMY_HASH, body.password)
        audit.record(db, Action.LOGIN_FAILED, user_id=None, ip=ip)
        db.commit()
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, INVALID_CREDENTIALS)
    password_ok = passwords.verify_password(user.password_hash, body.password)
    if is_locked(user):
        # Ta sama odpowiedź co przy złym haśle: blokada nie zdradza, że konto istnieje.
        audit.record(db, Action.LOGIN_FAILED, user_id=user.id, ip=ip, details={"reason": "locked"})
        db.commit()
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, INVALID_CREDENTIALS)
    if not user.active:
        audit.record(db, Action.LOGIN_FAILED, user_id=user.id, ip=ip)
        db.commit()
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, INVALID_CREDENTIALS)
    if not password_ok:
        register_failure(db, user, ip)
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, INVALID_CREDENTIALS)
    if passwords.needs_rehash(user.password_hash):
        user.password_hash = passwords.hash_password(body.password)
    db.commit()
    step = next_step(user)
    stage = Stage.TOTP if step == "totp" else Stage.SETUP
    set_session_cookie(response, store.create(user.id, stage))
    return {"next": step}


@router.post("/totp", response_model=None)
def submit_totp(
    body: CodeRequest, request: Request, response: Response, auth: Auth, db: DbSession, store: Store
) -> dict[str, str] | JSONResponse:
    token, session = auth
    if session.stage != Stage.TOTP:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, NOT_AUTHENTICATED)
    ip = client_ip(request)
    user = lock_user_row(db, session.user_id)
    if user is None or not user.active or user.totp_secret is None:
        store.destroy(token)
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, NOT_AUTHENTICATED)
    if is_locked(user):
        db.rollback()
        store.destroy(token)
        return locked_response(user)
    step = totp.verify(
        fields.decrypt(user.totp_secret, fields.totp_context(user.id)),
        body.code,
        user.totp_last_step,
    )
    if step is None:
        register_failure(db, user, ip)
        if is_locked(user):
            store.destroy(token)
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, INVALID_CODE)
    user.totp_last_step = step
    return complete_login(db, store, response, user, token, ip)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(request: Request, auth: Auth, db: DbSession, store: Store) -> Response:
    token, session = auth
    store.destroy(token)
    audit.record(db, Action.LOGOUT, user_id=session.user_id, ip=client_ip(request))
    db.commit()
    response = Response(status_code=status.HTTP_204_NO_CONTENT)
    response.delete_cookie(COOKIE_NAME, path="/api", secure=True, httponly=True, samesite="strict")
    return response


@router.get("/me")
def me(user: Annotated[User, Depends(current_user)]) -> dict[str, int | str]:
    return {"id": user.id, "login": user.login, "role": user.role.value}


class PasswordChangeRequest(BaseModel):
    current_password: str = Field(max_length=128)
    new_password: str = Field(max_length=256)


def setup_session(auth: Auth) -> tuple[str, SessionData]:
    token, session = auth
    if session.stage != Stage.SETUP:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, NOT_AUTHENTICATED)
    return token, session


SetupAuth = Annotated[tuple[str, SessionData], Depends(setup_session)]


def _setup_user(db: Session, store: SessionStore, token: str, session: SessionData) -> User:
    user = lock_user_row(db, session.user_id)
    if user is None or not user.active:
        store.destroy(token)
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, NOT_AUTHENTICATED)
    return user


@router.post("/password")
def change_password(
    body: PasswordChangeRequest,
    request: Request,
    response: Response,
    auth: SetupAuth,
    db: DbSession,
    store: Store,
) -> dict[str, NextStep]:
    """Wymuszona zmiana hasła tymczasowego przy pierwszym logowaniu (WF-03)."""
    token, session = auth
    ip = client_ip(request)
    user = _setup_user(db, store, token, session)
    if not passwords.verify_password(user.password_hash, body.current_password):
        register_failure(db, user, ip)
        if is_locked(user):
            store.destroy(token)
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, INVALID_CREDENTIALS)
    try:
        passwords.validate_new_password(body.new_password)
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    if body.new_password == body.current_password:
        db.rollback()
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "Nowe hasło musi różnić się od obecnego"
        )
    user.password_hash = passwords.hash_password(body.new_password)
    user.must_change_password = False
    audit.record(db, Action.PASSWORD_CHANGED, user_id=user.id, ip=ip)
    db.commit()
    step = next_step(user)
    # Zmiana hasła kończy wszystkie sesje konta (także ewentualną sesję intruza);
    # bieżąca dostaje nowy token. Przy skonfigurowanym TOTP dalej zwykły drugi etap.
    store.destroy_all_for_user(user.id)
    set_session_cookie(
        response, store.create(user.id, Stage.TOTP if step == "totp" else Stage.SETUP)
    )
    return {"next": step}


@router.post("/totp/setup")
def setup_totp(auth: SetupAuth, db: DbSession, store: Store) -> dict[str, str]:
    token, session = auth
    user = _setup_user(db, store, token, session)
    if user.must_change_password:
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "Najpierw zmień hasło")
    if user.totp_confirmed:
        db.rollback()
        raise HTTPException(
            status.HTTP_409_CONFLICT, "Uwierzytelnianie dwuskładnikowe jest już skonfigurowane"
        )
    secret = totp.new_secret()
    user.totp_secret = fields.encrypt(secret, fields.totp_context(user.id))
    user.totp_last_step = None
    db.commit()
    return {"secret": secret, "otpauth_uri": totp.provisioning_uri(secret, user.login)}


@router.post("/totp/confirm", response_model=None)
def confirm_totp(
    body: CodeRequest,
    request: Request,
    response: Response,
    auth: SetupAuth,
    db: DbSession,
    store: Store,
) -> dict[str, str] | JSONResponse:
    token, session = auth
    ip = client_ip(request)
    user = _setup_user(db, store, token, session)
    if user.must_change_password or user.totp_confirmed or user.totp_secret is None:
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "Najpierw rozpocznij konfigurację kodu")
    if is_locked(user):
        db.rollback()
        store.destroy(token)
        return locked_response(user)
    step = totp.verify(
        fields.decrypt(user.totp_secret, fields.totp_context(user.id)),
        body.code,
        user.totp_last_step,
    )
    if step is None:
        register_failure(db, user, ip)
        if is_locked(user):
            store.destroy(token)
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, INVALID_CODE)
    user.totp_confirmed = True
    user.totp_last_step = step
    audit.record(db, Action.TOTP_CONFIGURED, user_id=user.id, ip=ip)
    # Nowy drugi składnik: pozostałe sesje konta (np. rozpoczęte przed konfiguracją) są kończone.
    return complete_login(db, store, response, user, token, ip, end_other_sessions=True)
