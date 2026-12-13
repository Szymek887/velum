"""Podglądy widoku przeglądu: oryginał i wynik z maskami (WF-24).

Pliki podglądu i czasy klatek są danymi pośrednimi zadania: leżą w sejfie zaszyfrowane
kluczem zadania i znikają razem z nim po retencji (WF-37). Podgląd wyniku ma wersję
(``Job.preview_version``), która rośnie przy każdej korekcie i po każdym śledzeniu ręcznej
maski; zapisany podgląd jest aktualny, gdy ``preview_result_version == preview_version``.
"""

import io
import json
import logging
import uuid
from collections.abc import Callable
from contextlib import ExitStack

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import analysis_store
from app.config import get_settings
from app.models import Job, JobStatus
from app.vault.service import Vault, VaultNotFoundError
from app.worker import celery_app
from velum_engine.audio.conversion import make_converter
from velum_engine.contract import MediaInfo
from velum_engine.preview import AudioRedactor, SpeechAudioRedactor, render_previews

logger = logging.getLogger(__name__)

# Opóźnienie renderu podglądu wyniku: seria szybkich korekt daje jeden render.
PREVIEW_DEBOUNCE_S = 3
ORIGINAL = "preview-original"
FRAMES = "frames"
FAILED = "Nie udało się przygotować podglądu"

RedactorFactory = Callable[[], AudioRedactor]


def speech_redactor() -> AudioRedactor:
    """Dźwięk podglądu wyniku jak w renderze (M5): te same ustawienia audio i ten sam
    konwerter głosu co ``processing.run_render``, więc redaktor słyszy to, co usłyszy widz."""
    settings = get_settings().audio_settings()
    return SpeechAudioRedactor(settings, lambda: make_converter(settings))


AUDIO_REDACTOR: RedactorFactory = speech_redactor


def result_name(version: int) -> str:
    return f"preview-result-{version}"


def enqueue_preview(job_id: uuid.UUID, version: int) -> None:
    """Render podglądu wyniku w wersji ``version`` (po analizie, korekcie albo śledzeniu)."""
    celery_app.send_task(
        "velum.jobs.preview", args=[str(job_id), version], countdown=PREVIEW_DEBOUNCE_S
    )


def _lock(db: Session, job_id: uuid.UUID) -> Job | None:
    query = select(Job).where(Job.id == job_id).with_for_update()
    return db.scalars(query.execution_options(populate_existing=True)).one_or_none()


def _current(job: Job | None, version: int) -> bool:
    return (
        job is not None and job.status == JobStatus.DO_PRZEGLADU and job.preview_version == version
    )


def run_preview(
    db: Session,
    vault: Vault,
    job_id: uuid.UUID,
    version: int,
    *,
    render: Callable[..., list[int]] = render_previews,
    redactor: RedactorFactory | None = None,
) -> None:
    """Renderuje podgląd wyniku w wersji ``version`` (i podgląd oryginału, jeśli go brak).

    Zlecenie starszej wersji jest pomijane, a wynik renderu, w trakcie którego przyszła
    korekta, jest odrzucany, więc nieaktualny podgląd nigdy nie jest oznaczony jako aktualny.
    """
    job = db.get(Job, job_id, populate_existing=True)
    if not _current(job, version) or job.preview_result_version == version:
        db.rollback()
        return
    info = MediaInfo.from_json(job.media)
    tracks = analysis_store.load_tracks(db, vault, job_id)
    segments = analysis_store.load_segments(db, vault, job_id)
    config, style = job.config(), job.mask_style
    with_original = not job.preview_original
    db.rollback()
    try:
        with ExitStack() as stack:
            reader = stack.enter_context(vault.original_reader(job_id))
            original = (
                stack.enter_context(vault.open_blob_writer(job_id, ORIGINAL))
                if with_original
                else None
            )
            result = stack.enter_context(vault.open_blob_writer(job_id, result_name(version)))
            times = render(
                reader,
                info,
                tracks,
                original=original,
                result=result,
                redactor=(redactor or AUDIO_REDACTOR)(),
                segments=segments,
                config=config,
                style=style,
            )
        if with_original:
            vault.write_blob(job_id, FRAMES, io.BytesIO(json.dumps(times).encode()))
    except VaultNotFoundError:
        db.rollback()
        logger.info("Zadanie %s nie ma już danych w sejfie; podgląd pominięty", job_id)
        return
    except Exception:
        logger.exception("Podgląd zadania %s nie powiódł się", job_id)
        db.rollback()
        job = _lock(db, job_id)
        if job is not None:
            job.preview_error = FAILED
        db.commit()
        return
    job = _lock(db, job_id)
    if job is None:
        db.rollback()
        return
    if with_original:
        job.preview_original = True
    if not _current(job, version):
        db.commit()
        vault.remove_blob(job_id, result_name(version))
        return
    previous = job.preview_result_version
    job.preview_result_version = version
    job.preview_error = None
    db.commit()
    if previous is not None and previous != version:
        vault.remove_blob(job_id, result_name(previous))


def frame_times(vault: Vault, job_id: uuid.UUID) -> list[int]:
    return json.loads(b"".join(vault.read_blob(job_id, FRAMES)))
