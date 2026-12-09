"""Odczyt dziennika audytu dla administratora i IOD (WF-43). Brak operacji modyfikujących."""

from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import require_roles
from app.models import AuditLog, Role, User

router = APIRouter(prefix="/api/audit", tags=["audit"])


class AuditEntry(BaseModel):
    id: int
    user_id: int | None
    user_login: str | None = None
    action: str
    object_type: str | None
    object_id: str | None
    details: dict[str, Any]
    ip: str | None
    created_at: datetime


class AuditPage(BaseModel):
    items: list[AuditEntry]
    total: int


@router.get("")
def read_audit_log(
    _reader: Annotated[User, Depends(require_roles(Role.ADMIN, Role.IOD))],
    db: Annotated[Session, Depends(get_db)],
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
    action: str | None = None,
    user_id: int | None = None,
    login: str | None = None,
    since: Annotated[datetime | None, Query(alias="from")] = None,
    until: Annotated[datetime | None, Query(alias="to")] = None,
) -> AuditPage:
    """Wpisy od najnowszych. ``action`` zakończone kropką (np. ``job.``) filtruje po
    prefiksie; ``login`` wybiera wpisy jednego użytkownika; ``from`` włącznie, ``to`` wyłącznie."""
    query = select(AuditLog, User.login).outerjoin(User, User.id == AuditLog.user_id)
    if action is not None:
        if action.endswith("."):
            query = query.where(AuditLog.action.startswith(action, autoescape=True))
        else:
            query = query.where(AuditLog.action == action)
    if user_id is not None:
        query = query.where(AuditLog.user_id == user_id)
    if login is not None:
        # Filtr po loginie: IOD nie ma dostępu do listy kont, więc nie zna ich identyfikatorów.
        query = query.where(User.login == login.strip().lower())
    if since is not None:
        query = query.where(AuditLog.created_at >= since)
    if until is not None:
        query = query.where(AuditLog.created_at < until)
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = db.execute(query.order_by(AuditLog.id.desc()).limit(limit).offset(offset))
    items = [
        AuditEntry.model_validate(entry, from_attributes=True).model_copy(
            update={"user_login": login}
        )
        for entry, login in rows
    ]
    return AuditPage(items=items, total=total)
