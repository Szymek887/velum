"""Zadania Celery: przetwarzanie materiału i zadania okresowe uruchamiane przez beat."""

import logging
import uuid
from dataclasses import asdict

from sqlalchemy.orm import Session

from app import clock, previews, processing, tracking
from app.db import get_engine
from app.retention import sweep
from app.vault.service import get_vault
from app.worker import celery_app

logger = logging.getLogger(__name__)


@celery_app.task(name="velum.retention.sweep")
def retention_sweep() -> dict[str, int]:
    with Session(get_engine(), expire_on_commit=False) as db:
        report = sweep(db, get_vault(db))
    if any(asdict(report).values()):
        logger.info("Retencja: %s", report)
    return asdict(report)


@celery_app.task(name="velum.jobs.analyze")
def analyze_job(job_id: str, attempt: int) -> None:
    with Session(get_engine(), expire_on_commit=False) as db:
        processing.run_analysis(db, get_vault(db), uuid.UUID(job_id), attempt)


@celery_app.task(name="velum.jobs.render")
def render_job(job_id: str, attempt: int) -> None:
    with Session(get_engine(), expire_on_commit=False) as db:
        processing.run_render(db, get_vault(db), uuid.UUID(job_id), attempt)


@celery_app.task(name="velum.jobs.track")
def track_manual(job_id: str, track_id: int, requested_at: str) -> None:
    with Session(get_engine(), expire_on_commit=False) as db:
        tracking.run_tracking(db, get_vault(db), uuid.UUID(job_id), track_id, requested_at)


@celery_app.task(name="velum.jobs.preview")
def render_preview(job_id: str, version: int) -> None:
    with Session(get_engine(), expire_on_commit=False) as db:
        previews.run_preview(db, get_vault(db), uuid.UUID(job_id), version)


@celery_app.task(name="velum.maintenance.watchdog")
def watchdog() -> int:
    with Session(get_engine(), expire_on_commit=False) as db:
        requeue = processing.watchdog(db, clock.utcnow())
        stale = tracking.mark_stale(db, clock.utcnow())
    if stale:
        logger.warning("Śledzenie %s masek bez znaku życia oznaczone jako błąd", stale)
    for job_id, attempt, stage in requeue:
        logger.warning("Ponawiam zadanie %s (%s, próba %s)", job_id, stage, attempt)
        enqueue = processing.enqueue_analysis if stage == "analysis" else processing.enqueue_render
        try:
            enqueue(job_id, attempt)
        except Exception:
            # Następny przebieg po job_requeue_s spróbuje ponownie.
            logger.exception("Nie udało się zakolejkować zadania %s", job_id)
    return len(requeue)
