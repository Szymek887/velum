"""Retencja danych zadań (WF-10, WF-37, WF-38, WF-39, NF-14, rozdz. 7.2)."""

import logging
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import analysis_store, audit, clock, jobs
from app.audit import Action
from app.models import RETENTION_MIN_S, Job, JobStatus, SystemSettings, VaultEntry
from app.uploads import UploadStore
from app.vault.service import ORPHAN_MIN_AGE_S, Vault

logger = logging.getLogger(__name__)

# Zadanie bez przeglądu dłużej niż 7 dni od analizy wygasa (WF-38).
REVIEW_TIMEOUT = timedelta(days=7)
SWEEP_INTERVAL_S = 30

# Funkcje usuwające dane pośrednie zadania z bazy, wywoływane przed zniszczeniem klucza:
# ścieżki obiektów (Track) i transkrypcja (SpeechSegment), rozdz. 7.2.
PURGE_HOOKS: list[Callable[[Session, uuid.UUID], None]] = [analysis_store.purge]


@dataclass(frozen=True)
class SweepReport:
    expired_reviews: int
    shredded: int
    orphans_removed: int
    uploads_removed: int = 0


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


def _expire_unreviewed(db: Session) -> int:
    deadline = clock.utcnow() - REVIEW_TIMEOUT
    candidates = list(
        db.scalars(
            select(Job.id).where(Job.status == JobStatus.DO_PRZEGLADU, Job.analyzed_at <= deadline)
        )
    )
    db.rollback()
    expired = 0
    for job_id in candidates:
        job = _lock_job(db, job_id)
        if job is None or job.status != JobStatus.DO_PRZEGLADU:
            db.rollback()
            continue
        jobs.expire_unreviewed(job)
        audit.record(
            db, Action.JOB_EXPIRED, user_id=None, ip=None, object_type="job", object_id=job.id
        )
        db.commit()
        expired += 1
    return expired


def _shred_expired(db: Session, vault: Vault) -> int:
    now = clock.utcnow()
    candidates = list(
        db.scalars(
            select(Job.id)
            .join(VaultEntry, VaultEntry.job_id == Job.id)
            .where(Job.expires_at <= now)
            # Oryginał jest potrzebny do eksportu (rozdz. 7.2): zatwierdzone zadanie czeka
            # na koniec renderu, a jego dane znikają w pierwszym przebiegu po nim.
            .where(Job.status.not_in([JobStatus.ZATWIERDZONE, JobStatus.EKSPORT]))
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
    """Jeden przebieg harmonogramu: wygaszanie zadań bez przeglądu, usuwanie danych, sprzątanie."""
    expired_reviews = _expire_unreviewed(db)
    shredded = _shred_expired(db, vault)
    uploads_removed = UploadStore(db, vault.keys, vault.root).sweep_stale(clock.utcnow())
    orphans_removed = vault.sweep_orphans(min_age_s=orphan_min_age_s)
    db.rollback()
    return SweepReport(
        expired_reviews=expired_reviews,
        shredded=shredded,
        orphans_removed=orphans_removed,
        uploads_removed=uploads_removed,
    )
