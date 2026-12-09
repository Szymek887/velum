"""Przetwarzanie zadań w workerze: kolejkowanie, analiza i render (WF-11, WF-26, NF-19).

Każde uruchomienie ma numer próby (``Job.attempt``). Postęp i ``heartbeat_at`` są zapisywane
tylko wtedy, gdy numer próby wciąż się zgadza; inaczej próba jest przestarzała (watchdog
zlecił nową) i kończy się bez zapisu wyników. Watchdog ponawia zadania, których heartbeat
zamarł, np. po zabiciu workera.
"""

import logging
import shutil
import uuid
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path, PurePath
from zoneinfo import ZoneInfo

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app import analysis_store, audit, clock, jobs, reporters
from app.audit import Action
from app.config import get_settings
from app.models import Job, JobStatus, ResultFile
from app.vault.service import Vault
from app.worker import celery_app
from velum_engine.analyzers import (
    AudioAnalyzer,
    NullAudioAnalyzer,
    VideoAnalyzer,
)
from velum_engine.contract import MediaInfo
from velum_engine.media import EXTENSIONS
from velum_engine.pipeline import analyze, render
from velum_engine.vision.analyzer import VisionAnalyzer

logger = logging.getLogger(__name__)

PROGRESS_INTERVAL = timedelta(seconds=2)
RESULT_TZ = ZoneInfo("Europe/Warsaw")
# Długość nazwy wyniku podawanej użytkownikowi (kolumna ResultFile.filename).
RESULT_NAME_MAX = 255
FAILURE_MESSAGE = "Błąd przetwarzania materiału"
GAVE_UP_MESSAGE = "Przetwarzanie przerwane po kolejnych awariach"

Analyzers = Callable[[], tuple[VideoAnalyzer, AudioAnalyzer]]


_VISION: VisionAnalyzer | None = None


def default_analyzers() -> tuple[VideoAnalyzer, AudioAnalyzer]:
    """Analizatory używane przez worker: detektory obrazu (M4); mowa dochodzi w M5.

    Jeden analizator obrazu na proces, więc modele ładują się raz (przy pierwszym zadaniu).
    """
    global _VISION
    if _VISION is None:
        _VISION = VisionAnalyzer(get_settings().vision_settings())
    return _VISION, NullAudioAnalyzer()


ANALYZERS: Analyzers = default_analyzers


class Superseded(Exception):
    """Próba nie jest już aktualna: watchdog zlecił nową."""


def enqueue_analysis(job_id: uuid.UUID, attempt: int) -> None:
    """Wysyła zadanie analizy do kolejki ``processing`` (wywoływać po ``commit``)."""
    celery_app.send_task("velum.jobs.analyze", args=[str(job_id), attempt])


def enqueue_render(job_id: uuid.UUID, attempt: int) -> None:
    celery_app.send_task("velum.jobs.render", args=[str(job_id), attempt])


# Opóźnienie renderu podglądu po korekcie: seria szybkich korekt daje jeden render.
PREVIEW_DEBOUNCE_S = 3


def enqueue_tracking(job_id: uuid.UUID, track_id: int, requested_at: str) -> None:
    """Śledzenie ręcznej maski albo wydłużonego zakresu (WF-25)."""
    celery_app.send_task("velum.jobs.track", args=[str(job_id), track_id, requested_at])


def enqueue_preview(job_id: uuid.UUID, version: int) -> None:
    """Render podglądu wyniku w wersji ``version`` (po analizie albo po korekcie)."""
    celery_app.send_task(
        "velum.jobs.preview", args=[str(job_id), version], countdown=PREVIEW_DEBOUNCE_S
    )


def _locked(query):
    # Obiekt z mapy tożsamości sesji ma wartości sprzed blokady (sesje workera nie wygaszają
    # obiektów przy commit). Bez odświeżenia numer próby zmieniony przez watchdog byłby
    # niewidoczny i przestarzała próba zapisałaby swoje wyniki.
    return query.execution_options(populate_existing=True)


def _lock(db: Session, job_id: uuid.UUID) -> Job | None:
    return db.scalars(_locked(select(Job).where(Job.id == job_id).with_for_update())).one_or_none()


def claim(
    db: Session, job_id: uuid.UUID, attempt: int, allowed: set[JobStatus], working: JobStatus
) -> Job | None:
    """Przejmuje zadanie dla tej próby albo zwraca ``None`` (przestarzała, zły stan).

    Przyjmuje tylko zadania czekające w kolejce. Ponownie dostarczona wiadomość trwającej
    albo przerwanej próby jest pomijana; przerwaną próbę ponawia watchdog z nowym numerem,
    dzięki czemu każda próba jest liczona do ``job_max_attempts``.
    """
    job = _lock(db, job_id)
    if job is None or job.attempt != attempt or job.status not in allowed:
        db.rollback()
        return None
    job.status = working
    job.heartbeat_at = clock.utcnow()
    job.progress = 0.0
    job.eta_s = None
    job.error = None
    db.commit()
    return job


class ProgressWriter:
    """Zapisuje postęp, przewidywany czas i heartbeat najwyżej co 2 s (WF-11, NF-19)."""

    def __init__(self, db: Session, job_id: uuid.UUID, attempt: int) -> None:
        self.db = db
        self.job_id = job_id
        self.attempt = attempt
        self.started = clock.utcnow()
        self.last_write = self.started

    def __call__(self, value: float) -> None:
        now = clock.utcnow()
        if now - self.last_write < PROGRESS_INTERVAL:
            return
        elapsed = (now - self.started).total_seconds()
        eta = round(elapsed * (1 - value) / value) if value > 0 else None
        result = self.db.execute(
            update(Job)
            .where(Job.id == self.job_id, Job.attempt == self.attempt)
            .values(progress=min(max(value, 0.0), 1.0), eta_s=eta, heartbeat_at=now)
        )
        self.db.commit()
        self.last_write = now
        if result.rowcount == 0:
            raise Superseded()


_WORKING = (JobStatus.ANALIZA, JobStatus.EKSPORT)


def fail(db: Session, job_id: uuid.UUID, attempt: int, stage: str) -> bool:
    """Oznacza błąd aktualnej, trwającej próby; zwraca, czy ją oznaczono."""
    db.rollback()
    job = _lock(db, job_id)
    # Błąd tylko dla aktualnej, wciąż trwającej próby: duplikat nie psuje skończonego zadania.
    if job is None or job.attempt != attempt or job.status not in _WORKING:
        db.rollback()
        return False
    jobs.mark_failed(job)
    job.error = FAILURE_MESSAGE
    job.eta_s = None
    audit.record(
        db,
        Action.JOB_FAILED,
        user_id=None,
        ip=None,
        object_type="job",
        object_id=job.id,
        details={"stage": stage},
    )
    db.commit()
    return True


def run_analysis(
    db: Session,
    vault: Vault,
    job_id: uuid.UUID,
    attempt: int,
    *,
    analyzers: Analyzers | None = None,
) -> None:
    job = claim(db, job_id, attempt, {JobStatus.W_KOLEJCE}, JobStatus.ANALIZA)
    if job is None:
        return
    video, audio = (analyzers or ANALYZERS)()
    try:
        info = MediaInfo.from_json(job.media)
        # Profil usunięty po utworzeniu zadania jest pomijany: jego twarz zostanie zamaskowana.
        config = replace(job.config(), reporters=reporters.load(db, vault.keys, job.reporter_ids))
        with vault.original_reader(job_id) as reader:
            result = analyze(
                reader,
                info,
                config,
                video=video,
                audio=audio,
                progress=ProgressWriter(db, job_id, attempt),
            )
        job = _lock(db, job_id)
        if job is None or job.attempt != attempt:
            raise Superseded()
        analysis_store.save_result(db, vault, job_id, result)
        jobs.mark_analyzed(job)
        job.progress, job.eta_s, job.heartbeat_at = 1.0, None, clock.utcnow()
        audit.record(
            db, Action.JOB_ANALYZED, user_id=None, ip=None, object_type="job", object_id=job_id
        )
        db.commit()
    except Superseded:
        db.rollback()
        logger.info("Próba %s zadania %s jest nieaktualna", attempt, job_id)
    except Exception:
        logger.exception("Analiza zadania %s nie powiodła się", job_id)
        fail(db, job_id, attempt, "analysis")


def result_filename(source: str, info: MediaInfo, moment: datetime) -> str:
    """Nazwa wyniku ``<nazwa>_anon_<RRRRMMDD>.<rozszerzenie>`` (rozdz. 7.3), data w Warszawie."""
    suffix = f"_anon_{moment.astimezone(RESULT_TZ):%Y%m%d}.{EXTENSIONS[info.container]}"
    stem = (PurePath(source).stem or "material")[: RESULT_NAME_MAX - len(suffix)]
    return stem + suffix


def results_dir(root: Path, job_id: uuid.UUID) -> Path:
    return root / "results" / str(job_id)


def attempt_dir(root: Path, job_id: uuid.UUID, attempt: int) -> Path:
    """Katalog jednej próby renderu. Każda próba pisze i sprząta wyłącznie u siebie, więc
    przestarzała próba nie usunie ani nie podmieni pliku próby aktualnej."""
    return results_dir(root, job_id) / str(attempt)


def _remove_older_attempts(root: Path, job_id: uuid.UUID, attempt: int) -> None:
    """Usuwa pozostałości wcześniejszych prób (np. ``.part`` po zabitym workerze).

    Tylko starszych: spóźniona próba nie może skasować katalogu próby nowszej.
    """
    base = results_dir(root, job_id)
    if not base.is_dir():
        return
    for path in base.iterdir():
        if path.is_dir() and path.name.isdigit() and int(path.name) < attempt:
            shutil.rmtree(path, ignore_errors=True)


def run_render(db: Session, vault: Vault, job_id: uuid.UUID, attempt: int) -> None:
    """Renderuje wynik zatwierdzonego zadania (WF-26); zadania niezatwierdzonego nie rusza."""
    job = claim(db, job_id, attempt, {JobStatus.ZATWIERDZONE}, JobStatus.EKSPORT)
    if job is None:
        return
    target_dir = attempt_dir(vault.root, job_id, attempt)
    try:
        info = MediaInfo.from_json(job.media)
        filename = result_filename(job.source, info, clock.utcnow())
        tracks = analysis_store.load_tracks(db, vault, job_id)
        db.rollback()
        # Pozostałości po przerwanych próbach nie mogą trafić do wyniku ani zostać na dysku.
        _remove_older_attempts(vault.root, job_id, attempt)
        shutil.rmtree(target_dir, ignore_errors=True)
        # Na dysku stała nazwa: nazwa dla użytkownika trafia tylko do Content-Disposition,
        # więc długość ani znaki nazwy źródła nie mogą zepsuć zapisu.
        dst = target_dir / f"result.{EXTENSIONS[info.container]}"
        with vault.original_reader(job_id) as reader:
            render(
                reader,
                info,
                tracks,
                job.mask_style,
                dst,
                preset=get_settings().encoder_preset,
                progress=ProgressWriter(db, job_id, attempt),
            )
        job = _lock(db, job_id)
        if job is None or job.attempt != attempt:
            raise Superseded()
        db.merge(
            ResultFile(
                job_id=job_id,
                path=dst.relative_to(vault.root).as_posix(),
                filename=filename,
                container=info.container,
                video_codec=info.video_codec,
                audio_codec=info.audio_codec,
                size_bytes=dst.stat().st_size,
            )
        )
        job.status = JobStatus.GOTOWE
        job.progress, job.eta_s, job.heartbeat_at = 1.0, None, clock.utcnow()
        audit.record(
            db, Action.JOB_EXPORTED, user_id=None, ip=None, object_type="job", object_id=job_id
        )
        db.commit()
    except Superseded:
        db.rollback()
        logger.info("Próba %s zadania %s jest nieaktualna", attempt, job_id)
        # Własny katalog próby: wynik aktualnej próby leży gdzie indziej.
        shutil.rmtree(target_dir, ignore_errors=True)
    except Exception:
        logger.exception("Render zadania %s nie powiódł się", job_id)
        fail(db, job_id, attempt, "render")
        shutil.rmtree(target_dir, ignore_errors=True)


# Stan, w którym zadanie wraca do kolejki po awarii, i etap do ponownego zlecenia.
_REQUEUE = {
    JobStatus.ANALIZA: (JobStatus.W_KOLEJCE, "analysis"),
    JobStatus.EKSPORT: (JobStatus.ZATWIERDZONE, "render"),
}
_STAGE = {JobStatus.W_KOLEJCE: "analysis", JobStatus.ZATWIERDZONE: "render"}


def _lock_skip(db: Session, job_id: uuid.UUID) -> Job | None:
    query = select(Job).where(Job.id == job_id).with_for_update(skip_locked=True)
    return db.scalars(_locked(query)).one_or_none()


def _requeue_stale(db: Session, now: datetime) -> list[tuple[uuid.UUID, int, str]]:
    """Zadania przerwane awarią workera: nowa próba albo błąd po przekroczeniu limitu."""
    settings = get_settings()
    deadline = now - timedelta(seconds=settings.job_stale_s)
    candidates = list(
        db.scalars(
            select(Job.id).where(Job.status.in_(list(_REQUEUE)), Job.heartbeat_at <= deadline)
        )
    )
    db.rollback()
    requeue: list[tuple[uuid.UUID, int, str]] = []
    for job_id in candidates:
        job = _lock_skip(db, job_id)
        if job is None or job.status not in _REQUEUE or job.heartbeat_at > deadline:
            db.rollback()
            continue
        waiting, stage = _REQUEUE[job.status]
        job.attempt += 1
        job.stage_attempt += 1
        # Limit dotyczy prób bieżącego etapu: ponowienia analizy nie odbierają prób renderowi.
        if job.stage_attempt > settings.job_max_attempts:
            jobs.mark_failed(job)
            job.heartbeat_at = None
            job.error = GAVE_UP_MESSAGE
            audit.record(
                db,
                Action.JOB_FAILED,
                user_id=None,
                ip=None,
                object_type="job",
                object_id=job.id,
                details={"stage": stage, "reason": "attempts"},
            )
        else:
            job.status = waiting
            # W stanie oczekiwania heartbeat_at to chwila ostatniego zlecenia.
            job.heartbeat_at = now
            requeue.append((job.id, job.attempt, stage))
        db.commit()
    return requeue


def _reenqueue_lost(db: Session, now: datetime) -> list[tuple[uuid.UUID, int, str]]:
    """Zadania czekające podejrzanie długo, np. gdy wysłanie do Redis zawiodło po commicie.

    Zlecenie jest ponawiane z tym samym numerem próby; jeśli pierwsza wiadomość jednak
    dotrze, druga zostanie pominięta przy przejęciu zadania.
    """
    deadline = now - timedelta(seconds=get_settings().job_requeue_s)
    since = func.coalesce(Job.heartbeat_at, Job.approved_at, Job.created_at)
    candidates = list(
        db.scalars(select(Job.id).where(Job.status.in_(list(_STAGE)), since <= deadline))
    )
    db.rollback()
    requeue: list[tuple[uuid.UUID, int, str]] = []
    for job_id in candidates:
        job = _lock_skip(db, job_id)
        if job is None or job.status not in _STAGE:
            db.rollback()
            continue
        job.heartbeat_at = now
        requeue.append((job.id, job.attempt, _STAGE[job.status]))
        db.commit()
    return requeue


def watchdog(db: Session, now: datetime) -> list[tuple[uuid.UUID, int, str]]:
    """Ponawia zadania z zamarłym heartbeatem (NF-19) i zagubione zlecenia; zwraca, co
    trzeba zakolejkować. Zadania czekające krócej niż ``job_requeue_s`` nie są ruszane:
    mogą legalnie stać w kolejce za długimi analizami."""
    return _requeue_stale(db, now) + _reenqueue_lost(db, now)
