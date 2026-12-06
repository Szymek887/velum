"""Ustawienia retencji: odczyt dla zalogowanych, zmiana tylko przez administratora (WF-39)."""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app import audit
from app.audit import Action
from app.db import get_db
from app.deps import client_ip, current_user, require_roles
from app.models import RETENTION_MAX_S, RETENTION_MIN_S, Role, SystemSettings, User
from app.retention import get_settings_row

router = APIRouter(prefix="/api/settings", tags=["settings"])

DbSession = Annotated[Session, Depends(get_db)]
Admin = Annotated[User, Depends(require_roles(Role.ADMIN))]
LoggedIn = Annotated[User, Depends(current_user)]

INVALID_RETENTION = f"Retencja: {RETENTION_MIN_S} s ≤ domyślna ≤ maksymalna ≤ {RETENTION_MAX_S} s"


class RetentionUpdate(BaseModel):
    default_retention_s: int
    max_retention_s: int


class RetentionOut(BaseModel):
    default_retention_s: int
    max_retention_s: int
    min_retention_s: int = RETENTION_MIN_S
    limit_retention_s: int = RETENTION_MAX_S


def _out(row: SystemSettings) -> RetentionOut:
    return RetentionOut(
        default_retention_s=row.default_retention_s, max_retention_s=row.max_retention_s
    )


@router.get("/retention")
def read_retention(_user: LoggedIn, db: DbSession) -> RetentionOut:
    return _out(get_settings_row(db))


@router.put("/retention")
def update_retention(
    body: RetentionUpdate, request: Request, admin: Admin, db: DbSession
) -> RetentionOut:
    if not (RETENTION_MIN_S <= body.default_retention_s <= body.max_retention_s <= RETENTION_MAX_S):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, INVALID_RETENTION)
    row = get_settings_row(db, for_update=True)
    changes: dict[str, Any] = {}
    for field in ("default_retention_s", "max_retention_s"):
        old, new = getattr(row, field), getattr(body, field)
        if old != new:
            changes[field] = {"old": old, "new": new}
            setattr(row, field, new)
    if changes:
        # Zmiana nie działa wstecz: zadania zachowują retencję ustaloną przy tworzeniu.
        audit.record(
            db,
            Action.SETTINGS_UPDATED,
            user_id=admin.id,
            ip=client_ip(request),
            object_type="settings",
            object_id="retention",
            details=changes,
        )
    db.commit()
    return _out(row)
