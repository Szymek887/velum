"""Retencja danych zadań (WF-10, WF-39, rozdz. 7.2)."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import RETENTION_MIN_S, SystemSettings


def get_settings_row(db: Session, *, for_update: bool = False) -> SystemSettings:
    query = select(SystemSettings).where(SystemSettings.id == 1)
    if for_update:
        query = query.with_for_update()
    return db.scalars(query).one()


def validate_job_retention(db: Session, retention_s: int) -> int:
    """Sprawdza retencję zadania względem maksimum ustalonego przez administratora."""
    max_retention_s = get_settings_row(db).max_retention_s
    if not RETENTION_MIN_S <= retention_s <= max_retention_s:
        raise ValueError(f"Retencja musi wynosić od {RETENTION_MIN_S} s do {max_retention_s} s")
    return retention_s
