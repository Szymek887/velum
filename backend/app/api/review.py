"""Widok przeglądu (WF-24) i korekty redaktora (WF-25).

Odczyt: Redaktor (wszystkie zadania) i Operator (tylko własne). Administrator i IOD nie
widzą materiałów, bo przegląd zawiera dane osobowe. Otwarcie przeglądu trafia do dziennika
audytu raz na sesję, a nie przy każdym zapytaniu odtwarzacza.
"""

import logging
import uuid
from collections.abc import Callable
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app import analysis_store, audit, previews, ranges, review, tracking
from app.api.jobs import JobOut, Reviewer, Viewer, job_out, visible_job
from app.audit import Action
from app.db import get_db
from app.deps import client_ip, current_session, get_session_store
from app.models import Job, JobStatus, Role, Track, User
from app.sessions import SessionData, SessionStore
from app.vault.service import VaultNotFoundError, get_vault
from velum_engine.contract import Box, VideoCodec

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/jobs", tags=["review"])

TrackEnqueue = Callable[[uuid.UUID, int, str], None]
PreviewEnqueue = Callable[[uuid.UUID, int], None]


def get_track_enqueue() -> TrackEnqueue:
    return tracking.enqueue_tracking


def get_preview_enqueue() -> PreviewEnqueue:
    return previews.enqueue_preview


DbSession = Annotated[Session, Depends(get_db)]
Store = Annotated[SessionStore, Depends(get_session_store)]
Auth = Annotated[tuple[str, SessionData], Depends(current_session)]


class TrackOut(BaseModel):
    id: int
    category: str
    label: int
    source: str
    enabled: bool
    is_reporter: bool
    needs_review: bool
    confidence: float
    first_frame: int | None
    last_frame: int | None
    tracking: str | None


class WordOut(BaseModel):
    index: int
    text: str
    start_ms: int
    end_ms: int
    is_pii: bool
    pii_type: str | None
    redacted: bool
    edited: bool


class SegmentOut(BaseModel):
    id: int
    speaker: str
    is_reporter: bool
    start_ms: int
    end_ms: int
    # Język segmentu (WF-18); ``None`` dla analiz sprzed M5.
    language: str | None
    words: list[WordOut]


class MediaOut(BaseModel):
    container: str
    video_codec: str
    fps: list[int] | None
    frame_count: int | None
    width: int | None
    height: int | None
    rotation: int
    duration_ms: int


class PreviewOut(BaseModel):
    original: bool
    result_version: int | None
    version: int
    audio_processed: bool
    error: str | None


class ReviewOut(BaseModel):
    job: JobOut
    media: MediaOut
    tracks: list[TrackOut]
    segments: list[SegmentOut]
    preview: PreviewOut
    can_edit: bool
    # Liczba korekt redaktora: podawana w potwierdzeniu zatwierdzenia.
    corrections: int


class BoxesOut(BaseModel):
    # Klucz: identyfikator ścieżki; wartość: ramki ``[klatka, x, y, w, h]``.
    tracks: dict[int, list[list[int]]]


def can_edit(user: User, job: Job) -> bool:
    return user.role == Role.REDAKTOR and job.status == JobStatus.DO_PRZEGLADU


def readable_job(db: Session, job_id: uuid.UUID, user: User) -> Job:
    job = visible_job(db, job_id, user)
    try:
        review.ensure_readable(db, job)
    except review.ReviewUnavailable as error:
        code = status.HTTP_410_GONE if error.gone else status.HTTP_409_CONFLICT
        raise HTTPException(code, str(error)) from None
    return job


def track_out(summary: review.TrackSummary) -> TrackOut:
    row = summary.row
    return TrackOut(
        id=row.id,
        category=row.category.value,
        label=summary.label,
        source=row.source.value,
        enabled=row.enabled,
        is_reporter=row.is_reporter,
        needs_review=row.needs_review,
        confidence=row.confidence,
        first_frame=row.first_frame,
        last_frame=row.last_frame,
        tracking=row.tracking.value if row.tracking else None,
    )


def preview_out(job: Job) -> PreviewOut:
    return PreviewOut(
        original=job.preview_original,
        result_version=job.preview_result_version,
        version=job.preview_version,
        audio_processed=review.PREVIEW_AUDIO_PROCESSED,
        error=job.preview_error,
    )


@router.get("/{job_id}/review")
def read_review(
    job_id: uuid.UUID, request: Request, user: Viewer, auth: Auth, db: DbSession, store: Store
) -> ReviewOut:
    job = readable_job(db, job_id, user)
    vault = get_vault(db)
    info = review.media(job)
    tracks = [track_out(t) for t in review.tracks(db, vault, job.id)]
    segments = [
        SegmentOut(
            id=row.id,
            speaker=row.speaker,
            is_reporter=row.is_reporter,
            start_ms=row.start_ms,
            end_ms=row.end_ms,
            language=row.language,
            words=[
                WordOut(index=i, **word.__dict__)
                for i, word in enumerate(analysis_store.segment_words(vault, row))
            ],
        )
        for row in review.segments(db, job.id)
    ]
    token, _session = auth
    if store.first_time(token, f"review:{job.id}"):
        audit.record(
            db,
            Action.JOB_REVIEW_OPENED,
            user_id=user.id,
            ip=client_ip(request),
            object_type="job",
            object_id=job.id,
        )
    db.commit()
    return ReviewOut(
        job=job_out(db, job),
        media=MediaOut(
            container=info.container.value,
            video_codec=info.video_codec.value,
            fps=[info.fps.numerator, info.fps.denominator] if info.fps else None,
            frame_count=info.frame_count,
            width=info.width,
            height=info.height,
            rotation=info.rotation,
            duration_ms=round(info.duration_s * 1000),
        ),
        tracks=tracks,
        segments=segments,
        preview=preview_out(job),
        can_edit=can_edit(user, job),
        corrections=job.corrections,
    )


@router.get("/{job_id}/boxes")
def read_boxes(
    job_id: uuid.UUID,
    user: Viewer,
    db: DbSession,
    from_frame: Annotated[int, Query(ge=0)],
    to_frame: Annotated[int, Query(ge=0)],
) -> BoxesOut:
    job = readable_job(db, job_id, user)
    try:
        found = review.boxes_in_window(db, get_vault(db), job.id, from_frame, to_frame)
    except ValueError as error:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(error)) from None
    db.commit()
    return BoxesOut(
        tracks={tid: [[b.frame, b.x, b.y, b.w, b.h] for b in boxes] for tid, boxes in found.items()}
    )


# --- Korekty (WF-25): tylko Redaktor, tylko w stanie „do przeglądu” ---------------------


class TrackUpdate(BaseModel):
    enabled: bool | None = None
    first_frame: int | None = None
    last_frame: int | None = None


class ManualTrackCreate(BaseModel):
    frame: int = Field(ge=0)
    x: int
    y: int
    w: int
    h: int
    last_frame: int | None = Field(default=None, ge=0)


class WordUpdate(BaseModel):
    redacted: bool


TrackQueue = Annotated[TrackEnqueue, Depends(get_track_enqueue)]
PreviewQueue = Annotated[PreviewEnqueue, Depends(get_preview_enqueue)]


def _http(error: Exception) -> HTTPException:
    if isinstance(error, review.NotFound):
        return HTTPException(status.HTTP_404_NOT_FOUND, str(error))
    if isinstance(error, review.Conflict):
        return HTTPException(status.HTTP_409_CONFLICT, str(error))
    return HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(error))


CORRECTION_ERRORS = (review.NotFound, review.Conflict, review.Invalid)


def _finish(
    db: Session,
    job: Job,
    correction: review.Correction,
    user: User,
    request: Request,
    preview: PreviewEnqueue,
    tracking: TrackEnqueue,
) -> None:
    """Zapisuje korektę z wpisem w audycie, potem zleca podgląd i ewentualne śledzenie."""
    version = review.count_correction(job)
    requested_at = None
    if correction.track_id is not None:
        row = db.get(Track, correction.track_id)
        requested_at = row.tracking_at.isoformat()
    audit.record(
        db,
        Action.JOB_CORRECTED,
        user_id=user.id,
        ip=client_ip(request),
        object_type="job",
        object_id=job.id,
        details={"kind": correction.kind, "category": correction.category},
    )
    db.commit()
    # Zlecenia po zapisie; gdy kolejka chwilowo nie działa, redaktor ponawia z interfejsu.
    try:
        if requested_at is not None:
            tracking(job.id, correction.track_id, requested_at)
        preview(job.id, version)
    except Exception:
        logger.exception("Nie udało się zlecić śledzenia lub podglądu zadania %s", job.id)


def _summary(db: Session, job_id: uuid.UUID, track_id: int) -> TrackOut:
    summary = next(t for t in review.tracks(db, get_vault(db), job_id) if t.row.id == track_id)
    return track_out(summary)


@router.patch("/{job_id}/tracks/{track_id}")
def update_track(
    job_id: uuid.UUID,
    track_id: int,
    body: TrackUpdate,
    request: Request,
    user: Reviewer,
    db: DbSession,
    preview: PreviewQueue,
    tracking: TrackQueue,
) -> TrackOut:
    vault = get_vault(db)
    try:
        job = review.lock_for_edit(db, job_id)
        row = review.track_row(db, job.id, track_id)
        if body.first_frame is not None or body.last_frame is not None:
            first = row.first_frame if body.first_frame is None else body.first_frame
            last = row.last_frame if body.last_frame is None else body.last_frame
            correction = review.change_range(db, vault, review.media(job), row, first, last)
            if body.enabled is not None:
                review.set_enabled(row, body.enabled)
        elif body.enabled is not None:
            correction = review.set_enabled(row, body.enabled)
        else:
            raise review.Invalid("Brak zmian")
    except CORRECTION_ERRORS as error:
        db.rollback()
        raise _http(error) from None
    _finish(db, job, correction, user, request, preview, tracking)
    return _summary(db, job.id, track_id)


@router.post("/{job_id}/tracks", status_code=status.HTTP_201_CREATED)
def add_manual_track(
    job_id: uuid.UUID,
    body: ManualTrackCreate,
    request: Request,
    user: Reviewer,
    db: DbSession,
    preview: PreviewQueue,
    tracking: TrackQueue,
) -> TrackOut:
    vault = get_vault(db)
    try:
        job = review.lock_for_edit(db, job_id)
        box = Box(body.frame, body.x, body.y, body.w, body.h)
        row, correction = review.add_manual(
            db, vault, review.media(job), job.id, box, body.last_frame
        )
    except CORRECTION_ERRORS as error:
        db.rollback()
        raise _http(error) from None
    track_id = row.id
    _finish(db, job, correction, user, request, preview, tracking)
    return _summary(db, job.id, track_id)


@router.delete("/{job_id}/tracks/{track_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_manual_track(
    job_id: uuid.UUID,
    track_id: int,
    request: Request,
    user: Reviewer,
    db: DbSession,
    preview: PreviewQueue,
    tracking: TrackQueue,
) -> Response:
    try:
        job = review.lock_for_edit(db, job_id)
        correction = review.delete_manual(db, review.track_row(db, job.id, track_id))
    except CORRECTION_ERRORS as error:
        db.rollback()
        raise _http(error) from None
    _finish(db, job, correction, user, request, preview, tracking)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.patch("/{job_id}/segments/{segment_id}/words/{index}")
def update_word(
    job_id: uuid.UUID,
    segment_id: int,
    index: int,
    body: WordUpdate,
    request: Request,
    user: Reviewer,
    db: DbSession,
    preview: PreviewQueue,
    tracking: TrackQueue,
) -> WordOut:
    try:
        job = review.lock_for_edit(db, job_id)
        word, correction = review.set_word(
            db, get_vault(db), job.id, segment_id, index, body.redacted
        )
    except CORRECTION_ERRORS as error:
        db.rollback()
        raise _http(error) from None
    _finish(db, job, correction, user, request, preview, tracking)
    return WordOut(index=index, **word.__dict__)


# --- Podglądy (WF-24) --------------------------------------------------------------------

PREVIEW_MISSING = "Podgląd nie jest jeszcze gotowy"
STREAM_PIECE = 256 * 1024


def _stream(reader, start: int, length: int):
    try:
        reader.seek(start)
        remaining = length
        while remaining > 0:
            piece = reader.read(min(STREAM_PIECE, remaining))
            if not piece:
                break
            remaining -= len(piece)
            yield piece
    finally:
        reader.close()


def _serve(db: Session, job: Job, name: str, range_header: str | None) -> Response:
    """Odtwarzanie z sejfu z obsługą ``Range``; bez wpisu w audycie (audytowane jest
    otwarcie przeglądu), bez zapisu w pamięci podręcznej przeglądarki."""
    vault = get_vault(db)
    try:
        size = vault.blob_size(job.id, name)
        reader = vault.blob_reader(job.id, name)
    except (VaultNotFoundError, FileNotFoundError):
        raise HTTPException(status.HTTP_404_NOT_FOUND, PREVIEW_MISSING) from None
    media_type = "audio/mp4" if job.video_codec == VideoCodec.BRAK else "video/mp4"
    headers = {"Accept-Ranges": "bytes", "Cache-Control": "private, no-store"}
    try:
        span = ranges.parse_range(range_header, size)
    except ranges.RangeNotSatisfiable:
        reader.close()
        return Response(
            status_code=status.HTTP_416_RANGE_NOT_SATISFIABLE,
            headers={**headers, "Content-Range": f"bytes */{size}"},
        )
    db.rollback()
    if span is None:
        headers["Content-Length"] = str(size)
        return StreamingResponse(_stream(reader, 0, size), media_type=media_type, headers=headers)
    start, end = span
    headers["Content-Length"] = str(end - start + 1)
    headers["Content-Range"] = f"bytes {start}-{end}/{size}"
    return StreamingResponse(
        _stream(reader, start, end - start + 1),
        status_code=status.HTTP_206_PARTIAL_CONTENT,
        media_type=media_type,
        headers=headers,
    )


@router.get("/{job_id}/preview/original")
def preview_original(
    job_id: uuid.UUID,
    user: Viewer,
    db: DbSession,
    range_header: Annotated[str | None, Header(alias="Range")] = None,
) -> Response:
    job = readable_job(db, job_id, user)
    if not job.preview_original:
        raise HTTPException(status.HTTP_404_NOT_FOUND, PREVIEW_MISSING)
    return _serve(db, job, previews.ORIGINAL, range_header)


@router.get("/{job_id}/preview/result")
def preview_result(
    job_id: uuid.UUID,
    user: Viewer,
    db: DbSession,
    v: Annotated[int, Query(ge=0)],
    range_header: Annotated[str | None, Header(alias="Range")] = None,
) -> Response:
    """Podgląd wyniku w wersji ``v``; wersja nieaktualna albo jeszcze nieistniejąca → 404."""
    job = readable_job(db, job_id, user)
    if job.preview_result_version != v:
        raise HTTPException(status.HTTP_404_NOT_FOUND, PREVIEW_MISSING)
    return _serve(db, job, previews.result_name(v), range_header)


@router.post("/{job_id}/preview", status_code=status.HTTP_202_ACCEPTED)
def request_preview(
    job_id: uuid.UUID, user: Reviewer, db: DbSession, preview: PreviewQueue
) -> PreviewOut:
    """Ponowne zlecenie podglądu (np. po błędzie albo utracie zlecenia w kolejce)."""
    job = readable_job(db, job_id, user)
    if job.status != JobStatus.DO_PRZEGLADU:
        raise HTTPException(status.HTTP_409_CONFLICT, review.NOT_IN_REVIEW)
    job.preview_error = None
    db.commit()
    preview(job.id, job.preview_version)
    return preview_out(job)


@router.get("/{job_id}/frames")
def read_frame_times(job_id: uuid.UUID, user: Viewer, db: DbSession) -> list[int]:
    """Czasy kolejnych klatek podglądu w ms (od pierwszej klatki)."""
    job = readable_job(db, job_id, user)
    if not job.preview_original:
        raise HTTPException(status.HTTP_404_NOT_FOUND, PREVIEW_MISSING)
    return previews.frame_times(get_vault(db), job.id)
