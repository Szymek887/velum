"""Widok przeglądu (M6): wyniki analizy, odtwarzanie oryginału i korekty redaktora.

Wszystko działa tylko w stanie ``do_przegladu``. Oryginał i dane pośrednie są odszyfrowywane
w pamięci procesu (rozdz. 7.2); dziennik audytu nie zawiera ich treści (WF-43).
"""

import uuid
from collections.abc import Iterator
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app import analysis_store, audit
from app.api.jobs import visible_job
from app.audit import Action
from app.db import get_db
from app.deps import client_ip, require_roles
from app.models import Job, JobStatus, Role, SpeechSegment, Track, User
from app.vault.service import Vault, VaultNotFoundError, get_vault
from app.vault.stream import DecryptingReader
from velum_engine.contract import Container

router = APIRouter(prefix="/api/jobs", tags=["review"])

NOT_IN_REVIEW = "Zadanie nie czeka na przegląd"
NOT_FOUND = "Nie znaleziono zadania"

DbSession = Annotated[Session, Depends(get_db)]
Viewer = Annotated[User, Depends(require_roles(Role.OPERATOR, Role.REDAKTOR))]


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
