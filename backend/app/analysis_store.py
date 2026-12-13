"""Zapis wyników analizy w bazie, zaszyfrowanych kluczem zadania (WF-34, rozdz. 7.1).

Mapa masek i transkrypcja są danymi pośrednimi: trafiają do bazy tylko jako szyfrogram,
a po upływie retencji są usuwane razem z kluczem (WF-37).
"""

import json
import uuid
from dataclasses import asdict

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


def _seal_boxes(vault: Vault, job_id: uuid.UUID, boxes: list[contract.Box]) -> bytes:
    frames = [[b.frame, b.x, b.y, b.w, b.h] for b in boxes]
    return vault.seal(job_id, FRAMES_CONTEXT, json.dumps(frames).encode())


def _frame_range(boxes: list[contract.Box]) -> tuple[int | None, int | None]:
    if not boxes:
        return None, None
    frames = [b.frame for b in boxes]
    return min(frames), max(frames)


def track_boxes(vault: Vault, row: Track) -> list[contract.Box]:
    """Ramki ścieżki w kolejności klatek."""
    values = json.loads(vault.unseal(row.job_id, FRAMES_CONTEXT, row.frames_enc))
    return sorted((contract.Box(*v) for v in values), key=lambda b: b.frame)


def replace_boxes(db: Session, vault: Vault, row: Track, boxes: list[contract.Box]) -> None:
    """Zapisuje nowe ramki ścieżki (korekta redaktora) razem z jej zakresem klatek."""
    boxes = sorted(boxes, key=lambda b: b.frame)
    row.frames_enc = _seal_boxes(vault, row.job_id, boxes)
    row.first_frame, row.last_frame = _frame_range(boxes)
    db.flush()


def segment_words(vault: Vault, row: SpeechSegment) -> list[contract.Word]:
    values = json.loads(vault.unseal(row.job_id, WORDS_CONTEXT, row.words_enc))
    return [contract.Word(**value) for value in values]


def replace_words(
    db: Session, vault: Vault, row: SpeechSegment, words: list[contract.Word]
) -> None:
    payload = json.dumps([asdict(word) for word in words]).encode()
    row.words_enc = vault.seal(row.job_id, WORDS_CONTEXT, payload)
    db.flush()


def save_result(
    db: Session, vault: Vault, job_id: uuid.UUID, result: contract.AnalysisResult
) -> None:
    """Zastępuje wyniki zadania nowymi (ponowna analiza nie dubluje wierszy)."""
    purge(db, job_id)
    for track in result.tracks:
        first, last = _frame_range(track.boxes)
        db.add(
            Track(
                job_id=job_id,
                category=track.category,
                frames_enc=_seal_boxes(vault, job_id, track.boxes),
                first_frame=first,
                last_frame=last,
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
            words=segment_words(vault, row),
        )
        for row in rows
    ]
