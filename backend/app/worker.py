"""Worker Celery przetwarzający zadania anonimizacji."""

from celery import Celery

from app.config import get_settings

_settings = get_settings()

celery_app = Celery("velum", broker=_settings.redis_url, backend=_settings.redis_url)
celery_app.conf.update(
    # Zadanie przerwane awarią workera wraca do kolejki (NF-19).
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
)


@celery_app.task(name="velum.ping")
def ping() -> str:
    return "pong"
