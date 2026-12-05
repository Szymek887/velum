"""Retencja danych zadań (WF-10, WF-37, WF-38, WF-39, NF-14, rozdz. 7.2)."""

import logging
import uuid
from collections.abc import Callable
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import audit, clock
from app.audit import Action
from app.models import RETENTION_MIN_S, Job, JobStatus, SystemSettings, VaultEntry
from app.vault.service import ORPHAN_MIN_AGE_S, Vault

logger = logging.getLogger(__name__)

SWEEP_INTERVAL_S = 30

# Funkcje usuwające dane pośrednie zadania z bazy, wywoływane przed zniszczeniem klucza.
# M4 dopisze ścieżki obiektów (Track), M5 transkrypcję (SpeechSegment).
PURGE_HOOKS: list[Callable[[Session, uuid.UUID], None]] = []


@dataclass(frozen=True)
class SweepReport:
    shredded: int
    orphans_removed: int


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


def _lock_job(db: Session, job_id: uuid.UUID) -> Job | None:
    """Blokuje wiersz zadania; zadanie przetwarzane przez inny przebieg jest pomijane."""
    query = select(Job).where(Job.id == job_id).with_for_update(skip_locked=True)
    return db.scalars(query).one_or_none()


def _shred_expired(db: Session, vault: Vault) -> int:
    now = clock.utcnow()
    candidates = list(
        db.scalars(
            select(Job.id)
            .join(VaultEntry, VaultEntry.job_id == Job.id)
            .where(Job.expires_at <= now)
        )
    )
    db.rollback()
    shredded = 0
    for job_id in candidates:
        job = _lock_job(db, job_id)
        # Wpis mógł zniknąć w innym przebiegu między wyborem kandydatów a blokadą.
        if job is None or db.get(VaultEntry, job_id) is None:
            db.rollback()
            continue
        reason = "review_timeout" if job.status == JobStatus.WYGASLE else "retention"
        try:
            for hook in PURGE_HOOKS:
                hook(db, job_id)
            audit.record(
                db,
                Action.VAULT_SHREDDED,
                user_id=None,
                ip=None,
                object_type="job",
                object_id=job_id,
                details={"reason": reason},
            )
            # shred zatwierdza usunięcie klucza razem z wpisem audytu i danymi z hooków.
            vault.shred(job_id)
        except Exception:
            db.rollback()
            logger.exception("Nie udało się usunąć danych zadania %s", job_id)
            continue
        shredded += 1
    return shredded


def sweep(db: Session, vault: Vault, *, orphan_min_age_s: float = ORPHAN_MIN_AGE_S) -> SweepReport:
    """Jeden przebieg harmonogramu: usuwanie danych po terminie i sprzątanie."""
    shredded = _shred_expired(db, vault)
    orphans_removed = vault.sweep_orphans(min_age_s=orphan_min_age_s)
    db.rollback()
    return SweepReport(shredded=shredded, orphans_removed=orphans_removed)
