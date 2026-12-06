"""Przetwarzanie zadań w workerze: kolejkowanie, analiza i render (WF-11, WF-26, NF-19)."""

import uuid

from app.worker import celery_app


def enqueue_analysis(job_id: uuid.UUID, attempt: int) -> None:
    """Wysyła zadanie analizy do kolejki ``processing`` (wywoływać po ``commit``)."""
    celery_app.send_task("velum.jobs.analyze", args=[str(job_id), attempt])
