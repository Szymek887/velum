"""Przejścia stanu zadania, które wyznaczają termin usunięcia danych (WF-10, WF-38, rozdz. 7.2).

Funkcje zmieniają obiekt bez ``commit``: zapis należy do operacji, która je wywołuje.
Termin usunięcia jest kopiowany do wpisu sejfu, jeśli zadanie go ma.
"""

from datetime import datetime, timedelta

from sqlalchemy.orm import object_session

from app import clock
from app.models import Job, JobStatus, JobType, VaultEntry

INVALID_TRANSITION = "Niedozwolona zmiana stanu zadania"


def _require(condition: bool) -> None:
    if not condition:
        raise ValueError(INVALID_TRANSITION)


def _set_expiry(job: Job, expires_at: datetime) -> None:
    job.expires_at = expires_at
    session = object_session(job)
    entry = session.get(VaultEntry, job.id) if session is not None else None
    if entry is not None:
        entry.expires_at = expires_at


def _retention_from(job: Job, moment: datetime) -> None:
    _set_expiry(job, moment + timedelta(seconds=job.retention_s))


def mark_analyzed(job: Job) -> None:
    _require(job.status == JobStatus.ANALIZA)
    job.status = JobStatus.DO_PRZEGLADU
    job.analyzed_at = clock.utcnow()


def approve(job: Job) -> None:
    _require(job.status == JobStatus.DO_PRZEGLADU)
    now = clock.utcnow()
    job.status = JobStatus.ZATWIERDZONE
    job.approved_at = now
    _retention_from(job, now)


def reject(job: Job) -> None:
    # Odrzucenie uruchamia retencję tak samo jak zatwierdzenie (decyzja zakresu M2).
    _require(job.status == JobStatus.DO_PRZEGLADU)
    job.status = JobStatus.ODRZUCONE
    _retention_from(job, clock.utcnow())


def mark_failed(job: Job) -> None:
    """Błąd przetwarzania. Retencja biegnie od teraz, chyba że już biegła (po zatwierdzeniu),
    żeby oryginał zadania, które się nie powiodło, nie został w systemie bez końca."""
    _require(job.status in (JobStatus.ANALIZA, JobStatus.EKSPORT))
    job.status = JobStatus.BLAD
    if job.expires_at is None:
        _retention_from(job, clock.utcnow())


def end_stream(job: Job) -> None:
    _require(job.type == JobType.TRANSMISJA and job.ended_at is None)
    now = clock.utcnow()
    job.ended_at = now
    _retention_from(job, now)


def expire_unreviewed(job: Job) -> None:
    _require(job.status == JobStatus.DO_PRZEGLADU)
    job.status = JobStatus.WYGASLE
    _set_expiry(job, clock.utcnow())
