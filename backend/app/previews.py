"""Podglądy widoku przeglądu: oryginał i wynik z maskami (WF-24)."""

import uuid

from app.worker import celery_app

# Opóźnienie renderu podglądu wyniku: seria szybkich korekt daje jeden render.
PREVIEW_DEBOUNCE_S = 3


def enqueue_preview(job_id: uuid.UUID, version: int) -> None:
    """Render podglądu wyniku w wersji ``version`` (po analizie, korekcie albo śledzeniu)."""
    celery_app.send_task(
        "velum.jobs.preview", args=[str(job_id), version], countdown=PREVIEW_DEBOUNCE_S
    )
