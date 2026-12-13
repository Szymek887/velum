"""Zadania: tworzenie z wgranych plików, lista, szczegóły, przegląd, pobieranie wyniku i napisów.

Każdy plik partii jest osobnym zadaniem; plik niepoprawny dostaje własny błąd i nie
wstrzymuje pozostałych (WF-06, rozdz. 7.2). Parametry materiału pochodzą z walidacji pliku,
a nie z żądania.
"""

import logging
import shutil
import uuid
from collections.abc import Callable
from datetime import datetime
from pathlib import PurePath
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import audit, jobs, processing, review
from app.audit import Action
from app.config import get_settings
from app.db import get_db
from app.deps import client_ip, require_roles
from app.models import Job, JobStatus, JobType, ReporterProfile, ResultFile, Role, Upload, User
from app.retention import get_settings_row, validate_job_retention
from app.uploads import UploadError, UploadStore, get_upload_store
from app.vault.service import get_vault
from velum_engine.contract import (
    AudioRedaction,
    Category,
    Container,
    Language,
    MaskStyle,
    MediaInfo,
    VideoCodec,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/jobs", tags=["jobs"])

MAX_BATCH = 10
# Profili reporterów w jednym zadaniu (WF-09: jeden lub więcej); ograniczenie od nadużyć.
MAX_REPORTERS = 20
NOT_UPLOADED = "Plik nie został wgrany ani sprawdzony"
MP3_VOICE_ONLY = "Dla pliku MP3 dostępna jest tylko kategoria Głos"
UNKNOWN_REPORTER = "Nieznany profil reportera"
REPORTER_WITHOUT_VOICE = "Profil reportera bez próbki głosu"
NOT_FOUND = "Nie znaleziono zadania"
RESULT_NOT_READY = "Wynik nie jest gotowy"
NO_SUBTITLES = "Zadanie bez napisów"
# Napisy SRT i transkrypcja TXT leżą obok siebie (różnią się rozszerzeniem).
SUBTITLE_TYPES = {"srt": "application/x-subrip", "txt": "text/plain"}

DbSession = Annotated[Session, Depends(get_db)]
Creator = Annotated[User, Depends(require_roles(Role.OPERATOR, Role.REDAKTOR))]
Enqueue = Callable[[uuid.UUID, int], None]


def get_enqueue() -> Enqueue:
    return processing.enqueue_analysis


def get_render_enqueue() -> Enqueue:
    return processing.enqueue_render


def _send(enqueue: Enqueue, job_id: uuid.UUID, attempt: int) -> None:
    """Zadanie jest już zapisane; gdy kolejka chwilowo nie działa, zleci je watchdog."""
    try:
        enqueue(job_id, attempt)
    except Exception:
        logger.exception("Nie udało się zakolejkować zadania %s", job_id)


class JobCreate(BaseModel):
    upload_ids: list[uuid.UUID] = Field(min_length=1, max_length=MAX_BATCH)
    categories: list[Category] = Field(default_factory=lambda: list(Category), min_length=1)
    text_strict_mode: bool = False
    language: Language = Language.AUTO
    reporter_ids: list[int] = Field(default_factory=list, max_length=MAX_REPORTERS)
    retention_s: int | None = None
    mask_style: MaskStyle = MaskStyle.WYPELNIENIE
    audio_redaction: AudioRedaction = AudioRedaction.BIP

    @field_validator("upload_ids", "categories", "reporter_ids")
    @classmethod
    def _unique(cls, values: list[Any]) -> list[Any]:
        if len(set(values)) != len(values):
            raise ValueError("Wartości nie mogą się powtarzać")
        return values


class FileResult(BaseModel):
    upload_id: uuid.UUID
    job_id: uuid.UUID | None = None
    error: str | None = None


class BatchOut(BaseModel):
    batch_id: uuid.UUID | None
    results: list[FileResult]


class ResultOut(BaseModel):
    filename: str
    size_bytes: int
    # Napisy SRT i transkrypcja TXT do pobrania (WF-22); brak, gdy zadanie nie obejmowało mowy.
    has_subtitles: bool = False


class JobOut(BaseModel):
    id: uuid.UUID
    batch_id: uuid.UUID | None
    type: str
    source: str
    status: str
    container: str | None
    video_codec: str | None
    audio_codec: str | None
    width: int | None
    height: int | None
    duration_s: int | None
    categories: list[str]
    text_strict_mode: bool
    language: str
    reporter_ids: list[int]
    mask_style: str
    audio_redaction: str
    retention_s: int
    progress: float
    eta_s: int | None
    error: str | None
    created_at: datetime
    analyzed_at: datetime | None
    approved_at: datetime | None
    expires_at: datetime | None
    result: ResultOut | None


def job_out(db: Session, job: Job) -> JobOut:
    return job_with_result(job, db.get(ResultFile, job.id))


def job_with_result(job: Job, result: ResultFile | None) -> JobOut:

    def value(member: Any) -> Any:
        return member.value if member is not None else None

    return JobOut(
        id=job.id,
        batch_id=job.batch_id,
        type=job.type.value,
        source=job.source,
        status=job.status.value,
        container=value(job.container),
        video_codec=value(job.video_codec),
        audio_codec=value(job.audio_codec),
        width=job.width,
        height=job.height,
        duration_s=job.duration_s,
        categories=list(job.categories),
        text_strict_mode=job.text_strict_mode,
        language=job.language.value,
        reporter_ids=list(job.reporter_ids),
        mask_style=job.mask_style.value,
        audio_redaction=job.audio_redaction.value,
        retention_s=job.retention_s,
        progress=job.progress,
        eta_s=job.eta_s,
        error=job.error,
        created_at=job.created_at,
        analyzed_at=job.analyzed_at,
        approved_at=job.approved_at,
        expires_at=job.expires_at,
        result=ResultOut(
            filename=result.filename,
            size_bytes=result.size_bytes,
            has_subtitles=result.subtitles_path is not None,
        )
        if result
        else None,
    )


def _categories_for(info: MediaInfo, requested: list[Category]) -> list[str] | None:
    """Kategorie w kolejności specyfikacji; dla MP3 tylko Głos, ``None`` gdy nic nie zostaje."""
    chosen = set(requested)
    if info.container == Container.MP3:
        chosen &= {Category.GLOS}
    ordered = [c.value for c in Category if c in chosen]
    return ordered or None


def _create_job(
    db: Session,
    store: UploadStore,
    upload: Upload,
    body: JobCreate,
    retention_s: int,
    batch_id: uuid.UUID | None,
    user: User,
    ip: str | None,
) -> FileResult:
    info = MediaInfo.from_json(upload.media)
    categories = _categories_for(info, body.categories)
    if categories is None:
        return FileResult(upload_id=upload.id, error=MP3_VOICE_ONLY)
    if info.video_codec == VideoCodec.BRAK and body.reporter_ids:
        # WF-09: w nagraniu bez obrazu reportera rozpoznaje tylko próbka głosu.
        without_voice = db.scalars(
            select(ReporterProfile.id).where(
                ReporterProfile.id.in_(body.reporter_ids), ReporterProfile.voice_enc.is_(None)
            )
        ).first()
        if without_voice is not None:
            return FileResult(upload_id=upload.id, error=REPORTER_WITHOUT_VOICE)
    job = Job(
        id=upload.id,
        owner_id=user.id,
        type=JobType.PLIK,
        status=JobStatus.W_KOLEJCE,
        batch_id=batch_id,
        source=upload.filename,
        container=info.container,
        video_codec=info.video_codec,
        audio_codec=info.audio_codec,
        width=info.width,
        height=info.height,
        duration_s=round(info.duration_s),
        media=info.to_json(),
        categories=categories,
        text_strict_mode=body.text_strict_mode,
        language=body.language,
        reporter_ids=body.reporter_ids,
        mask_style=body.mask_style,
        audio_redaction=body.audio_redaction,
        retention_s=retention_s,
        attempt=1,
        stage_attempt=1,
    )
    upload_id = upload.id
    vault = get_vault(db)
    try:
        db.add(job)
        db.flush()
        store.promote(upload, vault)
        audit.record(
            db,
            Action.JOB_CREATED,
            user_id=user.id,
            ip=ip,
            object_type="job",
            object_id=job.id,
            details={
                "batch_id": str(batch_id) if batch_id else None,
                "container": info.container.value,
                "categories": categories,
            },
        )
        db.commit()
    except BaseException:
        # Wysyłka wraca razem z plikiem, więc użytkownik może spróbować ponownie bez
        # ponownego wysyłania materiału.
        db.rollback()
        store.undo_promote(upload_id, vault)
        raise
    store.finish_promote(upload_id)
    return FileResult(upload_id=upload_id, job_id=job.id)


@router.post("")
def create_jobs(
    body: JobCreate,
    request: Request,
    user: Creator,
    db: DbSession,
    enqueue: Annotated[Enqueue, Depends(get_enqueue)],
) -> BatchOut:
    retention_s = body.retention_s
    if retention_s is None:
        retention_s = get_settings_row(db).default_retention_s
    try:
        validate_job_retention(db, retention_s)
    except ValueError as error:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(error)) from None
    if body.reporter_ids:
        known = set(
            db.scalars(select(ReporterProfile.id).where(ReporterProfile.id.in_(body.reporter_ids)))
        )
        if known != set(body.reporter_ids):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, UNKNOWN_REPORTER)

    store = get_upload_store(db)
    batch_id = uuid.uuid4() if len(body.upload_ids) > 1 else None
    ip = client_ip(request)
    results: list[FileResult] = []
    for upload_id in body.upload_ids:
        try:
            upload = store.get(upload_id, user, lock=True)
        except UploadError:
            db.rollback()
            results.append(FileResult(upload_id=upload_id, error=NOT_UPLOADED))
            continue
        if upload.media is None:
            db.rollback()
            results.append(FileResult(upload_id=upload_id, error=NOT_UPLOADED))
            continue
        try:
            result = _create_job(db, store, upload, body, retention_s, batch_id, user, ip)
        except Exception:
            db.rollback()
            logger.exception("Nie udało się utworzyć zadania z wysyłki %s", upload_id)
            result = FileResult(upload_id=upload_id, error="Nie udało się utworzyć zadania")
        if result.job_id is None:
            db.rollback()
        else:
            _send(enqueue, result.job_id, 1)
        results.append(result)
    return BatchOut(batch_id=batch_id, results=results)


Viewer = Annotated[User, Depends(require_roles(Role.OPERATOR, Role.REDAKTOR))]


def visible_job(db: Session, job_id: uuid.UUID, user: User) -> Job:
    """Zadanie widoczne dla użytkownika: operator widzi tylko swoje, redaktor wszystkie."""
    job = db.get(Job, job_id)
    if job is None or (user.role == Role.OPERATOR and job.owner_id != user.id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, NOT_FOUND)
    return job


@router.get("")
def list_jobs(
    user: Viewer,
    db: DbSession,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
    job_status: Annotated[list[JobStatus] | None, Query(alias="status")] = None,
    batch_id: uuid.UUID | None = None,
) -> dict[str, Any]:
    query = select(Job)
    if user.role == Role.OPERATOR:
        query = query.where(Job.owner_id == user.id)
    if job_status:
        query = query.where(Job.status.in_(job_status))
    if batch_id is not None:
        query = query.where(Job.batch_id == batch_id)
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    rows = list(
        db.scalars(query.order_by(Job.created_at.desc(), Job.id).limit(limit).offset(offset))
    )
    # Pliki wynikowe całej strony jednym zapytaniem zamiast osobnego dla każdego zadania.
    results = {
        r.job_id: r
        for r in db.scalars(select(ResultFile).where(ResultFile.job_id.in_([j.id for j in rows])))
    }
    return {"items": [job_with_result(job, results.get(job.id)) for job in rows], "total": total}


@router.get("/{job_id}")
def read_job(job_id: uuid.UUID, user: Viewer, db: DbSession) -> JobOut:
    return job_out(db, visible_job(db, job_id, user))


Reviewer = Annotated[User, Depends(require_roles(Role.REDAKTOR))]


def _locked_job(db: Session, job_id: uuid.UUID) -> Job:
    query = select(Job).where(Job.id == job_id).with_for_update()
    # Wartości z chwili blokady, nie z wcześniejszego odczytu w tej samej sesji.
    job = db.scalars(query.execution_options(populate_existing=True)).one_or_none()
    if job is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, NOT_FOUND)
    return job


def _review(db: Session, job_id: uuid.UUID, user: User, request: Request, approve: bool) -> Job:
    job = _locked_job(db, job_id)
    try:
        if approve:
            # Ręczna maska w trakcie śledzenia nie ma jeszcze pełnego zakresu (WF-25).
            if review.tracking_pending(db, job.id):
                db.rollback()
                raise HTTPException(status.HTTP_409_CONFLICT, review.TRACKING_PENDING)
            jobs.approve(job)
            # Nowy numer próby unieważnia ewentualne starsze zlecenia renderu, a render
            # zaczyna od pierwszej próby swojego etapu.
            job.attempt += 1
            job.stage_attempt = 1
        else:
            jobs.reject(job)
    except ValueError as error:
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, str(error)) from None
    audit.record(
        db,
        Action.JOB_APPROVED if approve else Action.JOB_REJECTED,
        user_id=user.id,
        ip=client_ip(request),
        object_type="job",
        object_id=job.id,
    )
    db.commit()
    return job


@router.post("/{job_id}/approve")
def approve_job(
    job_id: uuid.UUID,
    request: Request,
    user: Reviewer,
    db: DbSession,
    enqueue: Annotated[Enqueue, Depends(get_render_enqueue)],
) -> JobOut:
    """Zatwierdzenie przez redaktora (T-02); dopiero ono pozwala wyrenderować wynik (WF-23)."""
    job = _review(db, job_id, user, request, approve=True)
    _send(enqueue, job.id, job.attempt)
    return job_out(db, job)


@router.post("/{job_id}/reject")
def reject_job(job_id: uuid.UUID, request: Request, user: Reviewer, db: DbSession) -> JobOut:
    """Odrzucenie (WF-27): wynik nie powstaje."""
    return job_out(db, _review(db, job_id, user, request, approve=False))


def _result(db: Session, job_id: uuid.UUID, user: User) -> ResultFile:
    job = visible_job(db, job_id, user)
    result = db.get(ResultFile, job.id)
    if result is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, RESULT_NOT_READY)
    return result


@router.get("/{job_id}/result")
def download_result(
    job_id: uuid.UUID, request: Request, user: Viewer, db: DbSession
) -> FileResponse:
    result = _result(db, job_id, user)
    path = get_settings().data_dir / result.path
    if not path.is_file():
        raise HTTPException(status.HTTP_404_NOT_FOUND, RESULT_NOT_READY)
    # Bez nazwy pliku w szczegółach: może zawierać nazwisko (WF-43).
    audit.record(
        db,
        Action.RESULT_DOWNLOADED,
        user_id=user.id,
        ip=client_ip(request),
        object_type="job",
        object_id=job_id,
    )
    db.commit()
    return FileResponse(path, filename=result.filename, media_type="application/octet-stream")


@router.get("/{job_id}/result/subtitles")
def download_subtitles(
    job_id: uuid.UUID,
    request: Request,
    user: Viewer,
    db: DbSession,
    subtitles_format: Annotated[Literal["srt", "txt"], Query(alias="format")],
) -> FileResponse:
    """Napisy SRT albo transkrypcja TXT wyniku (WF-22): te same uprawnienia co wynik."""
    result = _result(db, job_id, user)
    if result.subtitles_path is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, NO_SUBTITLES)
    path = (get_settings().data_dir / result.subtitles_path).with_suffix(f".{subtitles_format}")
    if not path.is_file():
        raise HTTPException(status.HTTP_404_NOT_FOUND, RESULT_NOT_READY)
    audit.record(
        db,
        Action.RESULT_SUBTITLES_DOWNLOADED,
        user_id=user.id,
        ip=client_ip(request),
        object_type="job",
        object_id=job_id,
        details={"format": subtitles_format},
    )
    db.commit()
    return FileResponse(
        path,
        filename=PurePath(result.filename).with_suffix(f".{subtitles_format}").name,
        media_type=f"{SUBTITLE_TYPES[subtitles_format]}; charset=utf-8",
    )


@router.delete("/{job_id}/result", status_code=status.HTTP_204_NO_CONTENT)
def delete_result(job_id: uuid.UUID, request: Request, user: Viewer, db: DbSession) -> Response:
    """Usuwa wynik razem z napisami i transkrypcją (leżą w katalogu wyników zadania)."""
    result = _result(db, job_id, user)
    db.delete(result)
    audit.record(
        db,
        Action.RESULT_DELETED,
        user_id=user.id,
        ip=client_ip(request),
        object_type="job",
        object_id=job_id,
    )
    db.commit()
    # Cały katalog wyników zadania, razem z ewentualnymi pozostałościami starszych prób.
    shutil.rmtree(processing.results_dir(get_settings().data_dir, job_id), ignore_errors=True)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
