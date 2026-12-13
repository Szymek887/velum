"""Widok przeglądu (M6): wyniki analizy, odtwarzanie oryginału i korekty redaktora.

Wszystko działa tylko w stanie ``do_przegladu``. Oryginał i dane pośrednie są odszyfrowywane
w pamięci procesu (rozdz. 7.2); dziennik audytu nie zawiera ich treści (WF-43).
"""

import uuid
from collections.abc import Iterator
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import analysis_store, audit
from app.api.jobs import visible_job
from app.audit import Action
from app.db import get_db
from app.deps import client_ip, require_roles
from app.models import Job, JobStatus, Role, SpeechSegment, Track, User
from app.vault.service import Vault, VaultNotFoundError, get_vault
from app.vault.stream import DecryptingReader
from velum_engine.contract import Container, TrackCategory, TrackSource

router = APIRouter(prefix="/api/jobs", tags=["review"])

NOT_IN_REVIEW = "Zadanie nie czeka na przegląd"
NOT_FOUND = "Nie znaleziono zadania"

DbSession = Annotated[Session, Depends(get_db)]
Viewer = Annotated[User, Depends(require_roles(Role.OPERATOR, Role.REDAKTOR))]
# Korekty i decyzje należą wyłącznie do redaktora (T-02).
Reviewer = Annotated[User, Depends(require_roles(Role.REDAKTOR))]


class TrackOut(BaseModel):
    id: int
    category: str
    confidence: float
    is_reporter: bool
    needs_review: bool
    enabled: bool
    source: str
    frames: list[list[int]]


class WordOut(BaseModel):
    text: str
    start_ms: int
    end_ms: int
    is_pii: bool
    pii_type: str | None
    redacted: bool


class SegmentOut(BaseModel):
    id: int
    speaker: str
    is_reporter: bool
    start_ms: int
    end_ms: int
    words: list[WordOut]


class AnalysisOut(BaseModel):
    media: dict[str, Any]
    tracks: list[TrackOut]
    segments: list[SegmentOut]


def track_out(vault: Vault, row: Track) -> TrackOut:
    return TrackOut(
        id=row.id,
        category=row.category.value,
        confidence=row.confidence,
        is_reporter=row.is_reporter,
        needs_review=row.needs_review,
        enabled=row.enabled,
        source=row.source.value,
        frames=analysis_store.frames_of(vault, row),
    )


def segment_out(vault: Vault, row: SpeechSegment) -> SegmentOut:
    return SegmentOut(
        id=row.id,
        speaker=row.speaker,
        is_reporter=row.is_reporter,
        start_ms=row.start_ms,
        end_ms=row.end_ms,
        words=[WordOut(**word) for word in analysis_store.words_of(vault, row)],
    )


def in_review(job: Job) -> Job:
    if job.status != JobStatus.DO_PRZEGLADU:
        raise HTTPException(status.HTTP_409_CONFLICT, NOT_IN_REVIEW)
    return job


@router.get("/{job_id}/analysis")
def read_analysis(job_id: uuid.UUID, request: Request, user: Viewer, db: DbSession) -> AnalysisOut:
    job = in_review(visible_job(db, job_id, user))
    vault = get_vault(db)
    try:
        out = AnalysisOut(
            media=job.media or {},
            tracks=[track_out(vault, row) for row in analysis_store.track_rows(db, job.id)],
            segments=[segment_out(vault, row) for row in analysis_store.segment_rows(db, job.id)],
        )
    except VaultNotFoundError:
        # Klucz zniszczony (retencja): dane pośrednie są nieczytelne (T-18).
        raise HTTPException(status.HTTP_404_NOT_FOUND, NOT_FOUND) from None
    audit.record(
        db,
        Action.REVIEW_ANALYSIS_VIEWED,
        user_id=user.id,
        ip=client_ip(request),
        object_type="job",
        object_id=job.id,
    )
    db.commit()
    return out


MEDIA_TYPES = {
    Container.MP4: "video/mp4",
    Container.MOV: "video/quicktime",
    Container.MP3: "audio/mpeg",
}
STREAM_PIECE = 256 * 1024


class RangeNotSatisfiable(Exception):
    """Zakres poza plikiem (416); celowo nie ``ValueError``, które oznacza nieczytelny nagłówek."""


def parse_range(header: str | None, size: int) -> tuple[int, int] | None:
    """Jeden zakres ``bytes=`` jako ``(start, koniec)`` włącznie; ``None`` to cały plik.

    Kilka zakresów naraz i nagłówek nieczytelny dają cały plik (RFC 9110 pozwala je pominąć),
    a zakres poza plikiem albo odwrócony daje 416.
    """
    if not header or not header.startswith("bytes=") or "," in header:
        return None
    first, _, last = header[len("bytes=") :].strip().partition("-")
    try:
        if first == "":
            suffix = int(last)
            if suffix <= 0 or size == 0:
                raise RangeNotSatisfiable
            return max(0, size - suffix), size - 1
        start = int(first)
        end = int(last) if last else size - 1
    except ValueError:
        return None
    if start >= size or start > end:
        raise RangeNotSatisfiable
    return start, min(end, size - 1)


def _pieces(reader: DecryptingReader, start: int, length: int) -> Iterator[bytes]:
    try:
        reader.seek(start)
        left = length
        while left > 0:
            piece = reader.read(min(STREAM_PIECE, left))
            if not piece:
                break
            left -= len(piece)
            yield piece
    finally:
        reader.close()


@router.get("/{job_id}/original", response_model=None)
def stream_original(
    job_id: uuid.UUID,
    request: Request,
    user: Viewer,
    db: DbSession,
    range_header: Annotated[str | None, Header(alias="range")] = None,
) -> Response:
    """Oryginał do odtwarzacza w przeglądzie: odszyfrowywany porcjami w pamięci, bez kopii."""
    job = in_review(visible_job(db, job_id, user))
    try:
        reader = get_vault(db).original_reader(job.id)
    except VaultNotFoundError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, NOT_FOUND) from None
    size = reader.seek(0, 2)
    try:
        selected = parse_range(range_header, size)
    except RangeNotSatisfiable:
        reader.close()
        return Response(
            status_code=status.HTTP_416_RANGE_NOT_SATISFIABLE,
            headers={"Content-Range": f"bytes */{size}"},
        )
    start, end = selected if selected else (0, size - 1)
    if start == 0:
        # Jeden wpis na rozpoczęcie odtwarzania, nie na każde przewinięcie (żądanie zakresu).
        audit.record(
            db,
            Action.REVIEW_ORIGINAL_VIEWED,
            user_id=user.id,
            ip=client_ip(request),
            object_type="job",
            object_id=job.id,
        )
        db.commit()
    length = end - start + 1
    headers = {
        "Accept-Ranges": "bytes",
        "Content-Length": str(length),
        "Cache-Control": "no-store",
        "X-Content-Type-Options": "nosniff",
    }
    if selected:
        headers["Content-Range"] = f"bytes {start}-{end}/{size}"
    media_type = (
        MEDIA_TYPES.get(job.container, "application/octet-stream")
        if job.container
        else "application/octet-stream"
    )
    return StreamingResponse(
        _pieces(reader, start, length),
        status_code=status.HTTP_206_PARTIAL_CONTENT if selected else status.HTTP_200_OK,
        media_type=media_type,
        headers=headers,
    )


# Korekty redaktora (WF-24, WF-25). Każda zmienia jeden obiekt i jest zapisywana od razu,
# pod blokadą wiersza zadania: zatwierdzenie nie może się z nią przepleść.

TRACK_NOT_FOUND = "Nie znaleziono maski"
SEGMENT_NOT_FOUND = "Nie znaleziono fragmentu transkrypcji"
WORD_NOT_FOUND = "Nie znaleziono słowa"
ONLY_MANUAL = "Usunąć można tylko maskę dodaną ręcznie; wykrytą wyłącz"
NO_VIDEO = "Materiał nie ma obrazu"
MIN_SIDE = 2


class TrackUpdate(BaseModel):
    enabled: bool


class Rect(BaseModel):
    x: int = Field(ge=0)
    y: int = Field(ge=0)
    w: int = Field(ge=MIN_SIDE)
    h: int = Field(ge=MIN_SIDE)


class ManualTrackCreate(BaseModel):
    start_frame: int = Field(ge=0)
    end_frame: int = Field(ge=0)
    box: Rect
    end_box: Rect | None = None


class WordUpdate(BaseModel):
    redacted: bool


class SegmentUpdate(BaseModel):
    is_reporter: bool


def _review_job(db: Session, job_id: uuid.UUID) -> Job:
    query = select(Job).where(Job.id == job_id).with_for_update()
    job = db.scalars(query.execution_options(populate_existing=True)).one_or_none()
    if job is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, NOT_FOUND)
    return in_review(job)


def _track(db: Session, job: Job, track_id: int) -> Track:
    row = db.get(Track, track_id)
    if row is None or row.job_id != job.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, TRACK_NOT_FOUND)
    return row


def _segment(db: Session, job: Job, segment_id: int) -> SpeechSegment:
    row = db.get(SpeechSegment, segment_id)
    if row is None or row.job_id != job.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, SEGMENT_NOT_FOUND)
    return row


def _unprocessable(detail: str) -> HTTPException:
    return HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail)


def _record(db: Session, action: Action, user: User, request: Request, job: Job, **details) -> None:
    audit.record(
        db,
        action,
        user_id=user.id,
        ip=client_ip(request),
        object_type="job",
        object_id=job.id,
        details=details,
    )


def manual_frames(body: ManualTrackCreate, media: dict[str, Any]) -> list[list[int]]:
    """Ramki ręcznej maski klatka po klatce; z ``end_box`` przesuwane liniowo.

    Współrzędne są w pikselach zdekodowanej klatki (przed obrotem), jak ramki z detektorów.
    """
    width, height, count = media.get("width"), media.get("height"), media.get("frame_count")
    if not width or not height or not count:
        raise HTTPException(status.HTTP_409_CONFLICT, NO_VIDEO)
    if body.start_frame > body.end_frame or body.end_frame >= count:
        raise _unprocessable(f"Zakres klatek: od 0 do {count - 1}, początek nie później niż koniec")
    end_box = body.end_box or body.box
    for rect in (body.box, end_box):
        if rect.x + rect.w > width or rect.y + rect.h > height:
            raise _unprocessable(f"Maska wychodzi poza kadr {width}×{height}")
    span = body.end_frame - body.start_frame
    frames = []
    for offset in range(span + 1):
        t = offset / span if span else 0.0

        def lerp(a: int, b: int, t: float = t) -> int:
            return int(a + (b - a) * t + 0.5)

        frames.append(
            [
                body.start_frame + offset,
                lerp(body.box.x, end_box.x),
                lerp(body.box.y, end_box.y),
                lerp(body.box.w, end_box.w),
                lerp(body.box.h, end_box.h),
            ]
        )
    return frames


@router.patch("/{job_id}/tracks/{track_id}")
def update_track(
    job_id: uuid.UUID,
    track_id: int,
    body: TrackUpdate,
    request: Request,
    user: Reviewer,
    db: DbSession,
) -> TrackOut:
    job = _review_job(db, job_id)
    row = _track(db, job, track_id)
    row.enabled = body.enabled
    _record(
        db, Action.REVIEW_TRACK_UPDATED, user, request, job, track_id=row.id, enabled=body.enabled
    )
    db.commit()
    return track_out(get_vault(db), row)


@router.post("/{job_id}/tracks", status_code=status.HTTP_201_CREATED)
def add_track(
    job_id: uuid.UUID,
    body: ManualTrackCreate,
    request: Request,
    user: Reviewer,
    db: DbSession,
) -> TrackOut:
    job = _review_job(db, job_id)
    frames = manual_frames(body, job.media or {})
    vault = get_vault(db)
    row = Track(
        job_id=job.id,
        category=TrackCategory.RECZNIE,
        frames_enc=analysis_store.seal_frames(vault, job.id, frames),
        confidence=1.0,
        is_reporter=False,
        needs_review=False,
        enabled=True,
        source=TrackSource.REDAKTOR,
    )
    db.add(row)
    db.flush()
    _record(db, Action.REVIEW_TRACK_ADDED, user, request, job, track_id=row.id, frames=len(frames))
    db.commit()
    return track_out(vault, row)


@router.delete("/{job_id}/tracks/{track_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_track(
    job_id: uuid.UUID, track_id: int, request: Request, user: Reviewer, db: DbSession
) -> Response:
    job = _review_job(db, job_id)
    row = _track(db, job, track_id)
    if row.source != TrackSource.REDAKTOR:
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, ONLY_MANUAL)
    db.delete(row)
    _record(db, Action.REVIEW_TRACK_DELETED, user, request, job, track_id=track_id)
    db.commit()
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
) -> SegmentOut:
    """Przywrócenie albo wycięcie słowa; treść słowa nie trafia do dziennika (WF-43)."""
    job = _review_job(db, job_id)
    row = _segment(db, job, segment_id)
    vault = get_vault(db)
    words = analysis_store.words_of(vault, row)
    if not 0 <= index < len(words):
        db.rollback()
        raise HTTPException(status.HTTP_404_NOT_FOUND, WORD_NOT_FOUND)
    words[index]["redacted"] = body.redacted
    row.words_enc = analysis_store.seal_words(vault, job.id, words)
    _record(
        db,
        Action.REVIEW_SEGMENT_UPDATED,
        user,
        request,
        job,
        segment_id=row.id,
        word=index,
        redacted=body.redacted,
    )
    db.commit()
    return segment_out(vault, row)


@router.patch("/{job_id}/segments/{segment_id}")
def update_segment(
    job_id: uuid.UUID,
    segment_id: int,
    body: SegmentUpdate,
    request: Request,
    user: Reviewer,
    db: DbSession,
) -> SegmentOut:
    """Wskazanie mówcy: wypowiedź reportera nie jest zmieniana ani wycinana (M5)."""
    job = _review_job(db, job_id)
    row = _segment(db, job, segment_id)
    row.is_reporter = body.is_reporter
    _record(
        db,
        Action.REVIEW_SEGMENT_UPDATED,
        user,
        request,
        job,
        segment_id=row.id,
        is_reporter=body.is_reporter,
    )
    db.commit()
    return segment_out(get_vault(db), row)
