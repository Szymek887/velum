"""Widok przeglądu (M6): wyniki analizy, odtwarzanie oryginału i korekty redaktora.

Wszystko działa tylko w stanie ``do_przegladu``. Oryginał i dane pośrednie są odszyfrowywane
w pamięci procesu (rozdz. 7.2); dziennik audytu nie zawiera ich treści (WF-43).
"""

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app import analysis_store, audit
from app.api.jobs import visible_job
from app.audit import Action
from app.db import get_db
from app.deps import client_ip, require_roles
from app.models import Job, JobStatus, Role, SpeechSegment, Track, User
from app.vault.service import Vault, VaultNotFoundError, get_vault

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
