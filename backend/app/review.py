"""Widok przeglądu i korekty redaktora (WF-24, WF-25): logika bez warstwy HTTP.

Ramki ścieżek i transkrypcja są zaszyfrowane kluczem zadania, więc odczyt wymaga istnienia
wpisu sejfu. Po retencji (crypto-shredding) dane przeglądu nie istnieją.
"""

import uuid
from collections import defaultdict
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import analysis_store
from app.models import Job, JobStatus, SpeechSegment, Track, VaultEntry
from app.vault.service import Vault
from velum_engine.contract import Box, MediaInfo, TrackCategory

# Zadanie ma wyniki analizy do przejrzenia w tych stanach.
READABLE = frozenset(
    {
        JobStatus.DO_PRZEGLADU,
        JobStatus.ZATWIERDZONE,
        JobStatus.EKSPORT,
        JobStatus.GOTOWE,
        JobStatus.ODRZUCONE,
    }
)
# Największe okno ramek w jednym zapytaniu (ok. 60 s przy 25 kl/s).
MAX_BOX_WINDOW = 1500
# Podgląd wyniku nie zawiera jeszcze zmian dźwięku: M5 podłącza redaktora dźwięku.
PREVIEW_AUDIO_PROCESSED = False

NOT_ANALYZED = "Analiza jeszcze trwa albo się nie powiodła"
SHREDDED = "Dane przeglądu zostały usunięte po upływie retencji"
WINDOW_INVALID = f"Zakres klatek: od ≤ do, najwyżej {MAX_BOX_WINDOW} klatek"


class ReviewUnavailable(Exception):
    """Przegląd niedostępny; ``gone`` oznacza dane usunięte po retencji."""

    def __init__(self, message: str, *, gone: bool = False) -> None:
        super().__init__(message)
        self.gone = gone


@dataclass(frozen=True)
class TrackSummary:
    row: Track
    label: int


def ensure_readable(db: Session, job: Job) -> None:
    if job.status == JobStatus.WYGASLE or (
        job.status in READABLE and db.get(VaultEntry, job.id) is None
    ):
        raise ReviewUnavailable(SHREDDED, gone=True)
    if job.status not in READABLE:
        raise ReviewUnavailable(NOT_ANALYZED)


def _track_rows(db: Session, job_id: uuid.UUID) -> list[Track]:
    return list(db.scalars(select(Track).where(Track.job_id == job_id).order_by(Track.id)))


def _fill_ranges(db: Session, vault: Vault, rows: list[Track]) -> None:
    """Zakres ścieżek zapisanych przed M6 (kolumny puste) liczony z ramek i zapisywany."""
    for row in rows:
        if row.first_frame is None:
            analysis_store.replace_boxes(db, vault, row, analysis_store.track_boxes(vault, row))


def tracks(db: Session, vault: Vault, job_id: uuid.UUID) -> list[TrackSummary]:
    """Ścieżki z numerem kolejnym w kategorii („Twarz 2”), w kolejności pierwszej klatki.

    Numer zależy od pierwszej klatki i identyfikatora, więc jest stały, dopóki redaktor nie
    zmieni zakresu ścieżki.
    """
    rows = _track_rows(db, job_id)
    _fill_ranges(db, vault, rows)
    rows.sort(key=lambda r: (r.first_frame if r.first_frame is not None else -1, r.id))
    counters: dict[TrackCategory, int] = defaultdict(int)
    out: list[TrackSummary] = []
    for row in rows:
        counters[row.category] += 1
        out.append(TrackSummary(row, counters[row.category]))
    return out


def segments(db: Session, job_id: uuid.UUID) -> list[SpeechSegment]:
    query = select(SpeechSegment).where(SpeechSegment.job_id == job_id)
    return list(db.scalars(query.order_by(SpeechSegment.start_ms, SpeechSegment.id)))


def media(job: Job) -> MediaInfo:
    return MediaInfo.from_json(job.media)


def boxes_in_window(
    db: Session, vault: Vault, job_id: uuid.UUID, start: int, end: int
) -> dict[int, list[Box]]:
    """Ramki wszystkich ścieżek w klatkach ``start..end`` (włącznie)."""
    if start < 0 or end < start or end - start + 1 > MAX_BOX_WINDOW:
        raise ValueError(WINDOW_INVALID)
    query = select(Track).where(
        Track.job_id == job_id,
        (Track.first_frame.is_(None)) | ((Track.first_frame <= end) & (Track.last_frame >= start)),
    )
    out: dict[int, list[Box]] = {}
    for row in db.scalars(query.order_by(Track.id)):
        inside = [b for b in analysis_store.track_boxes(vault, row) if start <= b.frame <= end]
        if inside:
            out[row.id] = inside
    return out
