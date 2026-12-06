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
    # Po tym czasie niepotwierdzone zadanie wraca do kolejki. Musi przekraczać czas
    # najdłuższego zadania (plik 30 min 4K na CPU), inaczej zadanie wykona się dwa razy.
    broker_transport_options={"visibility_timeout": 6 * 60 * 60},
    include=["app.tasks"],
    # Analiza i render (najwyżej 3 naraz) oraz zadania porządkowe mają osobne kolejki
    # i osobne workery, żeby długie przetwarzanie nie opóźniało usuwania danych.
    task_routes={
        "velum.jobs.*": {"queue": "processing"},
        "velum.retention.*": {"queue": "maintenance"},
        "velum.maintenance.*": {"queue": "maintenance"},
    },
    beat_schedule={
        # Usuwanie danych po upływie retencji co 30 s (WF-37, NF-14). Zaległe zlecenia
        # wygasają, zamiast się piętrzyć.
        "retention-sweep": {
            "task": "velum.retention.sweep",
            "schedule": 30.0,
            "options": {"expires": 25},
        },
        # Ponawianie zadań przerwanych awarią workera (NF-19).
        "jobs-watchdog": {
            "task": "velum.maintenance.watchdog",
            "schedule": 60.0,
            "options": {"expires": 55},
        },
    },
)


@celery_app.task(name="velum.ping")
def ping() -> str:
    return "pong"
