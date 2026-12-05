"""Zadania okresowe uruchamiane przez Celery beat."""

import logging
from dataclasses import asdict

from sqlalchemy.orm import Session

from app.db import get_engine
from app.retention import sweep
from app.vault.service import get_vault
from app.worker import celery_app

logger = logging.getLogger(__name__)


@celery_app.task(name="velum.retention.sweep")
def retention_sweep() -> dict[str, int]:
    with Session(get_engine(), expire_on_commit=False) as db:
        report = sweep(db, get_vault(db))
    if report.expired_reviews or report.shredded or report.orphans_removed:
        logger.info("Retencja: %s", report)
    return asdict(report)
