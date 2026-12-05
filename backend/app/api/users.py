"""Zarządzanie kontami przez administratora (WF-03)."""

import re
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import audit
from app.audit import Action
from app.db import get_db
from app.deps import client_ip, get_session_store, require_roles
from app.models import Role, User
from app.security import passwords
from app.sessions import SessionStore

router = APIRouter(prefix="/api/users", tags=["users"])

LOGIN_PATTERN = re.compile(r"[a-z0-9._-]{3,64}")

DbSession = Annotated[Session, Depends(get_db)]
Store = Annotated[SessionStore, Depends(get_session_store)]
Admin = Annotated[User, Depends(require_roles(Role.ADMIN))]


class UserCreate(BaseModel):
    login: str
    role: Role

    @field_validator("login")
    @classmethod
    def normalize_login(cls, value: str) -> str:
        login = value.strip().lower()
        if not LOGIN_PATTERN.fullmatch(login):
            raise ValueError("Login: 3–64 znaki, litery a–z, cyfry, kropka, myślnik, podkreślnik")
        return login


class UserUpdate(BaseModel):
    role: Role | None = None
    active: bool | None = None


class UserOut(BaseModel):
    id: int
    login: str
    role: Role
    active: bool
    totp_confirmed: bool
    locked_until: datetime | None


class CreatedUser(BaseModel):
    id: int
    login: str
    role: Role
    temporary_password: str = Field(description="Pokazywane tylko raz")


def _get_user(db: Session, user_id: int) -> User:
    user = db.scalars(select(User).where(User.id == user_id).with_for_update()).one_or_none()
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Nie znaleziono użytkownika")
    return user


def _out(user: User) -> UserOut:
    return UserOut(
        id=user.id,
        login=user.login,
        role=user.role,
        active=user.active,
        totp_confirmed=user.totp_confirmed,
        locked_until=user.locked_until,
    )


@router.post("", status_code=status.HTTP_201_CREATED)
def create_user(body: UserCreate, request: Request, admin: Admin, db: DbSession) -> CreatedUser:
    if db.scalars(select(User.id).where(User.login == body.login)).first() is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Login jest już zajęty")
    temporary_password = passwords.generate_temporary_password()
    user = User(
        login=body.login,
        role=body.role,
        password_hash=passwords.hash_password(temporary_password),
        must_change_password=True,
    )
    db.add(user)
    db.flush()
    audit.record(
        db,
        Action.USER_CREATED,
        user_id=admin.id,
        ip=client_ip(request),
        object_type="user",
        object_id=user.id,
        details={"role": body.role.value},
    )
    db.commit()
    return CreatedUser(
        id=user.id, login=user.login, role=user.role, temporary_password=temporary_password
    )


@router.get("")
def list_users(_admin: Admin, db: DbSession) -> list[UserOut]:
    return [_out(user) for user in db.scalars(select(User).order_by(User.id))]


@router.patch("/{user_id}")
def update_user(
    user_id: int, body: UserUpdate, request: Request, admin: Admin, db: DbSession, store: Store
) -> UserOut:
    if user_id == admin.id and (
        (body.role is not None and body.role != Role.ADMIN) or body.active is False
    ):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Nie można zmienić własnej roli ani zablokować własnego konta",
        )
    user = _get_user(db, user_id)
    changes: dict[str, Any] = {}
    if body.role is not None and body.role != user.role:
        changes["role"] = {"old": user.role.value, "new": body.role.value}
        user.role = body.role
    if body.active is not None and body.active != user.active:
        changes["active"] = {"old": user.active, "new": body.active}
        user.active = body.active
    if changes:
        audit.record(
            db,
            Action.USER_UPDATED,
            user_id=admin.id,
            ip=client_ip(request),
            object_type="user",
            object_id=user.id,
            details=changes,
        )
    db.commit()
    if changes:
        # Nowa rola lub blokada obowiązuje od razu: trwające sesje są kończone.
        store.destroy_all_for_user(user.id)
    return _out(user)


@router.post("/{user_id}/reset-2fa")
def reset_totp(
    user_id: int, request: Request, admin: Admin, db: DbSession, store: Store
) -> UserOut:
    user = _get_user(db, user_id)
    user.totp_secret = None
    user.totp_confirmed = False
    user.totp_last_step = None
    audit.record(
        db,
        Action.USER_TOTP_RESET,
        user_id=admin.id,
        ip=client_ip(request),
        object_type="user",
        object_id=user.id,
    )
    db.commit()
    store.destroy_all_for_user(user.id)
    return _out(user)


@router.post("/{user_id}/reset-password")
def reset_password(
    user_id: int, request: Request, admin: Admin, db: DbSession, store: Store
) -> dict[str, str]:
    user = _get_user(db, user_id)
    temporary_password = passwords.generate_temporary_password()
    user.password_hash = passwords.hash_password(temporary_password)
    user.must_change_password = True
    audit.record(
        db,
        Action.USER_UPDATED,
        user_id=admin.id,
        ip=client_ip(request),
        object_type="user",
        object_id=user.id,
        details={"password_reset": True},
    )
    db.commit()
    store.destroy_all_for_user(user.id)
    return {"temporary_password": temporary_password}
