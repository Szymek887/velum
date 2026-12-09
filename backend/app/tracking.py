"""Śledzenie ręcznych masek i wydłużonych zakresów w workerze (WF-25).

Zlecenie identyfikuje chwila ``Track.tracking_at``: nowsze zlecenie dla tej samej ścieżki
unieważnia starsze, a wynik spóźnionego zlecenia jest pomijany. Śledzenie działa tylko
w stanie ``do_przegladu``; po zatwierdzeniu albo odrzuceniu jego wynik nie trafia do bazy.
"""

import logging
import uuid
from collections.abc import Callable
from datetime import datetime, timedelta

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app import analysis_store, clock
from app.config import get_settings
from app.models import Job, JobStatus, Track
from app.previews import enqueue_preview
from app.vault.service import Vault
from app.worker import celery_app
from velum_engine.contract import Box, MediaInfo, TrackingState
from velum_engine.vision.manual import follow as follow_object

logger = logging.getLogger(__name__)

HEARTBEAT_INTERVAL = timedelta(seconds=2)

Follow = Callable[..., list[Box]]
PreviewEnqueue = Callable[[uuid.UUID, int], None]


def enqueue_tracking(job_id: uuid.UUID, track_id: int, requested_at: str) -> None:
    celery_app.send_task("velum.jobs.track", args=[str(job_id), track_id, requested_at])


class _Heartbeat:
    def __init__(self, db: Session, track_id: int) -> None:
        self.db, self.track_id = db, track_id
        self.last = clock.utcnow()

    def __call__(self, _value: float) -> None:
        now = clock.utcnow()
        if now - self.last < HEARTBEAT_INTERVAL:
            return
        self.db.execute(update(Track).where(Track.id == self.track_id).values(tracking_seen_at=now))
        self.db.commit()
        self.last = now


def _current(db: Session, job_id: uuid.UUID, track_id: int, requested_at: str, *, lock: bool):
    """Zadanie i ścieżka, jeśli zlecenie jest wciąż aktualne; inaczej ``None``."""
    query = select(Job).where(Job.id == job_id)
    if lock:
        query = query.with_for_update()
    job = db.scalars(query.execution_options(populate_existing=True)).one_or_none()
    row = db.get(Track, track_id, populate_existing=True)
    if (
        job is None
        or row is None
        or row.job_id != job_id
        or job.status != JobStatus.DO_PRZEGLADU
        or row.tracking != TrackingState.W_TOKU
        or row.tracking_at is None
        or row.tracking_at.isoformat() != requested_at
    ):
        return None
    return job, row


def _merge(existing: list[Box], found: list[Box]) -> list[Box]:
    """Nowe ramki uzupełniają ścieżkę; w klatkach, które już miała, zostają dotychczasowe."""
    frames = {b.frame for b in existing}
    return sorted(existing + [b for b in found if b.frame not in frames], key=lambda b: b.frame)


def run_tracking(
    db: Session,
    vault: Vault,
    job_id: uuid.UUID,
    track_id: int,
    requested_at: str,
    *,
    follow: Follow = follow_object,
    enqueue_preview: PreviewEnqueue = enqueue_preview,
) -> None:
    found = _current(db, job_id, track_id, requested_at, lock=False)
    if found is None:
        db.rollback()
        logger.info("Śledzenie ścieżki %s zadania %s jest nieaktualne", track_id, job_id)
        return
    job, row = found
    info = MediaInfo.from_json(job.media)
    boxes = analysis_store.track_boxes(vault, row)
    first, last, hold = row.tracking_first, row.tracking_last, row.tracking_hold
    settings = get_settings().vision_settings()
    db.rollback()
    heartbeat = _Heartbeat(db, track_id)
    try:
        tracked: list[Box] = []
        with vault.original_reader(job_id) as reader:
            if last is not None and last > boxes[-1].frame:
                tracked += follow(
                    reader,
                    info,
                    boxes[-1],
                    until=last,
                    hold_to_end=hold,
                    settings=settings,
                    progress=heartbeat,
                )
            if first is not None and first < boxes[0].frame:
                tracked += follow(
                    reader,
                    info,
                    boxes[0],
                    until=first,
                    backward=True,
                    hold_to_end=hold,
                    settings=settings,
                    progress=heartbeat,
                )
    except Exception:
        logger.exception("Śledzenie ścieżki %s zadania %s nie powiodło się", track_id, job_id)
        db.rollback()
        found = _current(db, job_id, track_id, requested_at, lock=True)
        if found is not None:
            # Ścieżka zostaje z dotychczasowymi ramkami, więc maskuje co najmniej klatkę
            # wskazaną przez redaktora; redaktor może zlecić śledzenie ponownie.
            found[1].tracking = TrackingState.BLAD
        db.commit()
        return
    found = _current(db, job_id, track_id, requested_at, lock=True)
    if found is None:
        db.rollback()
        return
    job, row = found
    analysis_store.replace_boxes(
        db, vault, row, _merge(analysis_store.track_boxes(vault, row), tracked)
    )
    row.tracking = TrackingState.GOTOWE
    row.tracking_first = row.tracking_last = None
    # Maski się zmieniły, więc podgląd wyniku trzeba odświeżyć (to nie jest nowa korekta).
    job.preview_version += 1
    version = job.preview_version
    db.commit()
    try:
        enqueue_preview(job_id, version)
    except Exception:
        logger.exception("Nie udało się zlecić podglądu zadania %s", job_id)


def mark_stale(db: Session, now: datetime) -> int:
    """Śledzenie bez znaku życia dłużej niż ``job_stale_s`` (np. po awarii workera) → błąd."""
    deadline = now - timedelta(seconds=get_settings().job_stale_s)
    seen = func.coalesce(Track.tracking_seen_at, Track.tracking_at)
    result = db.execute(
        update(Track)
        .where(Track.tracking == TrackingState.W_TOKU, seen <= deadline)
        .values(tracking=TrackingState.BLAD)
    )
    db.commit()
    return result.rowcount
