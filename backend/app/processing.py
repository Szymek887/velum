"""Przetwarzanie zadań w workerze: kolejkowanie, analiza i render (WF-11, WF-26, NF-19).

Każde uruchomienie ma numer próby (``Job.attempt``). Postęp i ``heartbeat_at`` są zapisywane
tylko wtedy, gdy numer próby wciąż się zgadza; inaczej próba jest przestarzała (watchdog
zlecił nową) i kończy się bez zapisu wyników. Watchdog ponawia zadania, których heartbeat
zamarł, np. po zabiciu workera.
"""

import logging
import shutil
import threading
import uuid
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path, PurePath
from zoneinfo import ZoneInfo

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app import analysis_store, audit, clock, jobs, previews, reporters
from app.audit import Action
from app.config import get_settings
from app.models import Job, JobStatus, ResultFile
from app.vault.service import Vault
from app.worker import celery_app
from velum_engine.analyzers import AudioAnalyzer, VideoAnalyzer
from velum_engine.audio import subtitles
from velum_engine.audio.analyzer import SpeechAnalyzer
from velum_engine.audio.conversion import VoiceConverter, make_converter
from velum_engine.audio.settings import AudioSettings
from velum_engine.contract import Category, MediaInfo, SpeechSegment
from velum_engine.media import EXTENSIONS
from velum_engine.pipeline import analyze, render
from velum_engine.vision.analyzer import VisionAnalyzer

logger = logging.getLogger(__name__)

PROGRESS_INTERVAL = timedelta(seconds=2)
# Co tyle wątek znaku życia odświeża heartbeat próby (znacznie poniżej job_stale_s).
KEEPALIVE_INTERVAL = timedelta(seconds=20)
RESULT_TZ = ZoneInfo("Europe/Warsaw")
# Długość nazwy wyniku podawanej użytkownikowi (kolumna ResultFile.filename).
RESULT_NAME_MAX = 255
FAILURE_MESSAGE = "Błąd przetwarzania materiału"
GAVE_UP_MESSAGE = "Przetwarzanie przerwane po kolejnych awariach"

Analyzers = Callable[[], tuple[VideoAnalyzer, AudioAnalyzer]]
# Konwerter zmiany głosu tworzony z ustawień (w testach zastępowany atrapą).
VoiceFactory = Callable[[AudioSettings], VoiceConverter]


_VISION: VisionAnalyzer | None = None
_SPEECH: SpeechAnalyzer | None = None


def default_analyzers() -> tuple[VideoAnalyzer, AudioAnalyzer]:
    """Analizatory używane przez worker: detektory obrazu (M4) i analiza mowy (M5).

    Po jednym analizatorze na proces, więc modele ładują się raz (przy pierwszym zadaniu,
    które ich potrzebuje).
    """
    global _VISION, _SPEECH
    settings = get_settings()
    if _VISION is None:
        _VISION = VisionAnalyzer(settings.vision_settings())
    if _SPEECH is None:
        _SPEECH = SpeechAnalyzer(settings.audio_settings())
    return _VISION, _SPEECH


ANALYZERS: Analyzers = default_analyzers


class Superseded(Exception):
    """Próba nie jest już aktualna: watchdog zlecił nową."""


def enqueue_analysis(job_id: uuid.UUID, attempt: int) -> None:
    """Wysyła zadanie analizy do kolejki ``processing`` (wywoływać po ``commit``)."""
    celery_app.send_task("velum.jobs.analyze", args=[str(job_id), attempt])


def enqueue_render(job_id: uuid.UUID, attempt: int) -> None:
    celery_app.send_task("velum.jobs.render", args=[str(job_id), attempt])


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


_WORKING = (JobStatus.ANALIZA, JobStatus.EKSPORT)


class ProgressWriter:
    """Zapisuje postęp, przewidywany czas i heartbeat najwyżej co 2 s (WF-11, NF-19)."""

    def __init__(self, db: Session, job_id: uuid.UUID, attempt: int) -> None:
        self.db = db
        self.job_id = job_id
        self.attempt = attempt
        self.started = clock.utcnow()
        self.last_write = self.started
        # Ostatnie wywołanie (także pominięte przez ograniczenie częstości zapisu): po nim
        # wątek znaku życia ocenia, czy przetwarzanie wciąż idzie.
        self.last_call = self.started

    def __call__(self, value: float) -> None:
        now = clock.utcnow()
        self.last_call = now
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


class Keepalive:
    """Odświeża ``heartbeat_at`` próby w osobnym wątku i osobnej sesji, gdy przetwarzanie
    długo nie raportuje postępu: ładowanie modeli mowy, fragment Whispera albo kNN-VC przy
    obciążonym procesorze, dekodowanie i kodowanie dźwięku (NF-19).

    Watchdog nadal wykrywa zabity worker (wątek ginie z procesem) i zawieszoną próbę: wątek
    przestaje odświeżać, gdy od ostatniego wywołania postępu minęło ``job_stale_s``, więc
    zawieszona próba zostaje ponowiona najpóźniej po dwóch takich okresach.
    """

    def __init__(self, db: Session, writer: ProgressWriter) -> None:
        self._bind = db.get_bind()
        self._writer = writer
        self._quiet = timedelta(seconds=get_settings().job_stale_s)
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="velum-keepalive", daemon=True)

    def __enter__(self) -> "Keepalive":
        self._thread.start()
        return self

    def __exit__(self, *exc) -> None:
        self._stop.set()
        self._thread.join()

    def _run(self) -> None:
        while not self._stop.wait(KEEPALIVE_INTERVAL.total_seconds()):
            now = clock.utcnow()
            if now - self._writer.last_call > self._quiet:
                continue
            try:
                with Session(self._bind) as session:
                    session.execute(
                        update(Job)
                        .where(
                            Job.id == self._writer.job_id,
                            Job.attempt == self._writer.attempt,
                            Job.status.in_(_WORKING),
                        )
                        .values(heartbeat_at=now)
                    )
                    session.commit()
            except Exception:
                # Następna próba za KEEPALIVE_INTERVAL; zapis postępu nadal odświeża heartbeat.
                logger.warning("Nie udało się odświeżyć znaku życia zadania", exc_info=True)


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
        writer = ProgressWriter(db, job_id, attempt)
        with vault.original_reader(job_id) as reader, Keepalive(db, writer):
            result = analyze(
                reader,
                info,
                config,
                video=video,
                audio=audio,
                progress=writer,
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
        _request_preview(job_id, job.preview_version)
    except Superseded:
        db.rollback()
        logger.info("Próba %s zadania %s jest nieaktualna", attempt, job_id)
    except Exception:
        logger.exception("Analiza zadania %s nie powiodła się", job_id)
        fail(db, job_id, attempt, "analysis")


def _request_preview(job_id: uuid.UUID, version: int) -> None:
    """Podglądy do przeglądu (M6). Błąd kolejki nie psuje analizy: podgląd można zlecić
    ponownie z widoku przeglądu."""
    try:
        previews.enqueue_preview(job_id, version)
    except Exception:
        logger.exception("Nie udało się zlecić podglądu zadania %s", job_id)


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


def _write_subtitles(
    target_dir: Path, info: MediaInfo, segments: list[SpeechSegment] | None
) -> Path | None:
    """Napisy SRT i transkrypcja TXT obok wyniku; zwraca ścieżkę napisów albo ``None``, gdy
    zadanie nie ma mowy (bez kategorii Głos, bez ścieżki dźwiękowej, bez wykrytych słów).

    Zawierają tylko to, co słychać w wyniku: wycięte słowa są zastąpione ``[usunięto]``,
    a mówcy mają etykiety bez nazwisk (WF-22).
    """
    if segments is None or info.audio_codec is None:
        return None
    text = subtitles.to_srt(segments)
    if not text:
        return None
    srt = target_dir / "result.srt"
    # Końce linii zawsze \n, niezależnie od systemu, na którym działa worker.
    srt.write_text(text, encoding="utf-8", newline="\n")
    srt.with_suffix(".txt").write_text(subtitles.to_text(segments), encoding="utf-8", newline="\n")
    return srt


def run_render(
    db: Session,
    vault: Vault,
    job_id: uuid.UUID,
    attempt: int,
    *,
    voice: VoiceFactory | None = None,
) -> None:
    """Renderuje wynik zatwierdzonego zadania (WF-26); zadania niezatwierdzonego nie rusza.

    Przy kategorii Głos dźwięk jest zmieniany według przejrzanej transkrypcji (bip lub cisza,
    zmiana głosu osób postronnych), a obok wyniku powstają napisy i transkrypcja.
    """
    job = claim(db, job_id, attempt, {JobStatus.ZATWIERDZONE}, JobStatus.EKSPORT)
    if job is None:
        return
    target_dir = attempt_dir(vault.root, job_id, attempt)
    try:
        info = MediaInfo.from_json(job.media)
        filename = result_filename(job.source, info, clock.utcnow())
        tracks = analysis_store.load_tracks(db, vault, job_id)
        # Bez kategorii Głos dźwięk jest kopiowany bez zmian i napisy nie powstają.
        speech = Category.GLOS.value in job.categories
        segments = analysis_store.load_segments(db, vault, job_id) if speech else None
        redaction = job.audio_redaction
        audio_settings = get_settings().audio_settings()
        make_voice = voice or make_converter
        db.rollback()
        # Pozostałości po przerwanych próbach nie mogą trafić do wyniku ani zostać na dysku.
        _remove_older_attempts(vault.root, job_id, attempt)
        shutil.rmtree(target_dir, ignore_errors=True)
        # Na dysku stała nazwa: nazwa dla użytkownika trafia tylko do Content-Disposition,
        # więc długość ani znaki nazwy źródła nie mogą zepsuć zapisu.
        dst = target_dir / f"result.{EXTENSIONS[info.container]}"
        writer = ProgressWriter(db, job_id, attempt)
        with vault.original_reader(job_id) as reader, Keepalive(db, writer):
            render(
                reader,
                info,
                tracks,
                job.mask_style,
                dst,
                preset=get_settings().encoder_preset,
                progress=writer,
                segments=segments,
                audio_redaction=redaction,
                # Model zmiany głosu ładuje się dopiero, gdy są osoby postronne.
                voice=lambda: make_voice(audio_settings),
                audio_settings=audio_settings,
            )
        srt = _write_subtitles(target_dir, info, segments)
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
                subtitles_path=srt.relative_to(vault.root).as_posix() if srt else None,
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
