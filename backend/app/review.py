"""Widok przeglądu i korekty redaktora (WF-24, WF-25): logika bez warstwy HTTP.

Ramki ścieżek i transkrypcja są zaszyfrowane kluczem zadania, więc odczyt wymaga istnienia
wpisu sejfu. Po retencji (crypto-shredding) dane przeglądu nie istnieją.
"""

import uuid
from collections import defaultdict
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import analysis_store, clock
from app.models import Job, JobStatus, SpeechSegment, Track, VaultEntry
from app.vault.service import Vault
from velum_engine.contract import (
    Box,
    Category,
    MediaInfo,
    TrackCategory,
    TrackingState,
    TrackSource,
    Word,
)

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
# Podgląd wyniku zawiera zmiany dźwięku z renderu (``previews.speech_redactor``, M5).
PREVIEW_AUDIO_PROCESSED = True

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


# --- Korekty redaktora (WF-25) ---------------------------------------------------------

NOT_IN_REVIEW = "Zadanie nie jest już w przeglądzie"
TRACK_NOT_FOUND = "Nie znaleziono maski"
WORD_NOT_FOUND = "Nie znaleziono słowa"
TRACKING_PENDING = "Poczekaj na zakończenie śledzenia ręcznych masek"
TRACKING_BUSY = "Trwa śledzenie tej maski; poczekaj na jego zakończenie"
AUTO_NOT_DELETABLE = "Maski wykrytej automatycznie nie można usunąć; można ją wyłączyć"
RANGE_INVALID = "Zakres maski musi mieścić się w materiale, a początek nie może być po końcu"
RANGE_DISJOINT = "Nowy zakres musi obejmować co najmniej jedną klatkę obecnej maski"
BOX_INVALID = "Ramka maski musi mieścić się w kadrze i mieć co najmniej 4 × 4 px"
# Najmniejszy bok ręcznej maski w pikselach klatki.
MIN_BOX_SIDE = 4


class NotFound(LookupError):
    pass


class Conflict(Exception):
    pass


class Invalid(ValueError):
    pass


@dataclass(frozen=True)
class Correction:
    """Opis korekty do dziennika audytu: rodzaj i kategoria, bez treści (WF-43)."""

    kind: str
    category: str
    # Zlecić śledzenie ścieżki (ręczna maska albo wydłużony zakres).
    track_id: int | None = None


def lock_for_edit(db: Session, job_id: uuid.UUID) -> Job:
    """Zadanie zablokowane do korekty (``FOR UPDATE``); tylko w stanie ``do_przegladu``."""
    query = select(Job).where(Job.id == job_id).with_for_update()
    job = db.scalars(query.execution_options(populate_existing=True)).one_or_none()
    if job is None:
        raise NotFound("Nie znaleziono zadania")
    if job.status != JobStatus.DO_PRZEGLADU:
        raise Conflict(NOT_IN_REVIEW)
    return job


def tracking_pending(db: Session, job_id: uuid.UUID) -> bool:
    query = select(Track.id).where(Track.job_id == job_id, Track.tracking == TrackingState.W_TOKU)
    return db.scalars(query.limit(1)).first() is not None


def track_row(db: Session, job_id: uuid.UUID, track_id: int) -> Track:
    row = db.get(Track, track_id)
    if row is None or row.job_id != job_id:
        raise NotFound(TRACK_NOT_FOUND)
    return row


def set_enabled(row: Track, enabled: bool) -> Correction:
    row.enabled = enabled
    # Redaktor sprawdził niepewną ścieżkę i zdecydował.
    row.needs_review = False
    kind = "track_enabled" if enabled else "track_disabled"
    return Correction(kind, row.category.value)


def _request_tracking(row: Track, first: int | None, last: int | None, *, hold: bool) -> None:
    row.tracking = TrackingState.W_TOKU
    row.tracking_first, row.tracking_last, row.tracking_hold = first, last, hold
    row.tracking_at = clock.utcnow()


def change_range(
    db: Session, vault: Vault, info: MediaInfo, row: Track, first: int, last: int
) -> Correction:
    """Skrócenie przycina ramki; wydłużenie zleca śledzenie do nowych granic, a maska
    zostaje do granicy także po zgubieniu obiektu (redaktor zażądał tego zakresu)."""
    if row.tracking == TrackingState.W_TOKU:
        raise Conflict(TRACKING_BUSY)
    frame_count = info.frame_count or 0
    if not 0 <= first <= last < frame_count:
        raise Invalid(RANGE_INVALID)
    boxes = analysis_store.track_boxes(vault, row)
    kept = [b for b in boxes if first <= b.frame <= last]
    if not kept:
        raise Invalid(RANGE_DISJOINT)
    analysis_store.replace_boxes(db, vault, row, kept)
    extend_back = first if first < kept[0].frame else None
    extend_forward = last if last > kept[-1].frame else None
    tracked = extend_back is not None or extend_forward is not None
    if tracked:
        _request_tracking(row, extend_back, extend_forward, hold=True)
    return Correction("track_range", row.category.value, row.id if tracked else None)


def add_manual(
    db: Session,
    vault: Vault,
    info: MediaInfo,
    job_id: uuid.UUID,
    box: Box,
    last_frame: int | None,
) -> tuple[Track, Correction]:
    """Ręczna maska (WF-25): ramka w klatce, którą worker dalej śledzi do przodu."""
    frame_count = info.frame_count or 0
    width, height = info.width or 0, info.height or 0
    last = frame_count - 1 if last_frame is None else last_frame
    if not 0 <= box.frame <= last < frame_count:
        raise Invalid(RANGE_INVALID)
    if (
        box.w < MIN_BOX_SIDE
        or box.h < MIN_BOX_SIDE
        or box.x < 0
        or box.y < 0
        or box.x + box.w > width
        or box.y + box.h > height
    ):
        raise Invalid(BOX_INVALID)
    row = Track(
        job_id=job_id,
        category=TrackCategory.RECZNIE,
        frames_enc=b"",
        confidence=1.0,
        source=TrackSource.REDAKTOR,
    )
    db.add(row)
    db.flush()
    analysis_store.replace_boxes(db, vault, row, [box])
    tracked = last > box.frame
    if tracked:
        _request_tracking(row, None, last, hold=False)
    return row, Correction("manual_added", row.category.value, row.id if tracked else None)


def delete_manual(db: Session, row: Track) -> Correction:
    if row.source != TrackSource.REDAKTOR:
        raise Conflict(AUTO_NOT_DELETABLE)
    db.delete(row)
    db.flush()
    return Correction("manual_removed", row.category.value)


def set_word(
    db: Session, vault: Vault, job_id: uuid.UUID, segment_id: int, index: int, redacted: bool
) -> tuple[Word, Correction]:
    row = db.get(SpeechSegment, segment_id)
    if row is None or row.job_id != job_id:
        raise NotFound(WORD_NOT_FOUND)
    words = analysis_store.segment_words(vault, row)
    if not 0 <= index < len(words):
        raise NotFound(WORD_NOT_FOUND)
    words[index].redacted = redacted
    words[index].edited = True
    analysis_store.replace_words(db, vault, row, words)
    kind = "word_redacted" if redacted else "word_restored"
    return words[index], Correction(kind, Category.GLOS.value)


def count_correction(job: Job) -> int:
    """Liczy korektę (statystyki, WF-40) i unieważnia podgląd wyniku; zwraca nową wersję."""
    job.corrections += 1
    job.preview_version += 1
    return job.preview_version
