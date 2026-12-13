"""Zapis wyników analizy w bazie, zaszyfrowanych kluczem zadania (WF-34, rozdz. 7.1).

Mapa masek i transkrypcja są danymi pośrednimi: trafiają do bazy tylko jako szyfrogram,
a po upływie retencji są usuwane razem z kluczem (WF-37).
"""

import json
import uuid
from dataclasses import asdict
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.models import SpeechSegment, Track
from app.vault.service import Vault
from velum_engine import contract

FRAMES_CONTEXT = "tracks.frames"
WORDS_CONTEXT = "speech_segments.words"


def purge(db: Session, job_id: uuid.UUID) -> None:
    """Usuwa ścieżki obiektów i transkrypcję zadania (bez ``commit``)."""
    db.execute(delete(Track).where(Track.job_id == job_id))
    db.execute(delete(SpeechSegment).where(SpeechSegment.job_id == job_id))


def save_result(
    db: Session, vault: Vault, job_id: uuid.UUID, result: contract.AnalysisResult
) -> None:
    """Zastępuje wyniki zadania nowymi (ponowna analiza nie dubluje wierszy)."""
    purge(db, job_id)
    for track in result.tracks:
        frames = [[b.frame, b.x, b.y, b.w, b.h] for b in track.boxes]
        db.add(
            Track(
                job_id=job_id,
                category=track.category,
                frames_enc=vault.seal(job_id, FRAMES_CONTEXT, json.dumps(frames).encode()),
                confidence=track.confidence,
                is_reporter=track.is_reporter,
                needs_review=track.needs_review,
                enabled=track.enabled,
                source=track.source,
            )
        )
    for segment in result.segments:
        words = [asdict(word) for word in segment.words]
        db.add(
            SpeechSegment(
                job_id=job_id,
                speaker=segment.speaker,
                is_reporter=segment.is_reporter,
                start_ms=segment.start_ms,
                end_ms=segment.end_ms,
                language=segment.language,
                words_enc=vault.seal(job_id, WORDS_CONTEXT, json.dumps(words).encode()),
            )
        )
    db.flush()


def load_tracks(db: Session, vault: Vault, job_id: uuid.UUID) -> list[contract.Track]:
    rows = db.scalars(select(Track).where(Track.job_id == job_id).order_by(Track.id))
    return [
        contract.Track(
            category=row.category,
            boxes=[
                contract.Box(*values)
                for values in json.loads(vault.unseal(job_id, FRAMES_CONTEXT, row.frames_enc))
            ],
            confidence=row.confidence,
            is_reporter=row.is_reporter,
            needs_review=row.needs_review,
            enabled=row.enabled,
            source=row.source,
        )
        for row in rows
    ]


def load_segments(db: Session, vault: Vault, job_id: uuid.UUID) -> list[contract.SpeechSegment]:
    rows = db.scalars(
        select(SpeechSegment).where(SpeechSegment.job_id == job_id).order_by(SpeechSegment.id)
    )
    return [
        contract.SpeechSegment(
            speaker=row.speaker,
            is_reporter=row.is_reporter,
            start_ms=row.start_ms,
            end_ms=row.end_ms,
            language=row.language,
            words=[
                contract.Word(**word)
                for word in json.loads(vault.unseal(job_id, WORDS_CONTEXT, row.words_enc))
            ],
        )
        for row in rows
    ]


# Odczyt i zapis pojedynczych wierszy na potrzeby przeglądu i korekt redaktora (M6).


def frames_of(vault: Vault, row: Track) -> list[list[int]]:
    """Ramki ścieżki jako ``[klatka, x, y, w, h]``."""
    return json.loads(vault.unseal(row.job_id, FRAMES_CONTEXT, row.frames_enc))


def seal_frames(vault: Vault, job_id: uuid.UUID, frames: list[list[int]]) -> bytes:
    return vault.seal(job_id, FRAMES_CONTEXT, json.dumps(frames).encode())


def words_of(vault: Vault, row: SpeechSegment) -> list[dict[str, Any]]:
    return json.loads(vault.unseal(row.job_id, WORDS_CONTEXT, row.words_enc))


def seal_words(vault: Vault, job_id: uuid.UUID, words: list[dict[str, Any]]) -> bytes:
    return vault.seal(job_id, WORDS_CONTEXT, json.dumps(words).encode())


def track_rows(db: Session, job_id: uuid.UUID) -> list[Track]:
    return list(db.scalars(select(Track).where(Track.job_id == job_id).order_by(Track.id)))


def segment_rows(db: Session, job_id: uuid.UUID) -> list[SpeechSegment]:
    return list(
        db.scalars(
            select(SpeechSegment)
            .where(SpeechSegment.job_id == job_id)
            .order_by(SpeechSegment.start_ms, SpeechSegment.id)
        )
    )
