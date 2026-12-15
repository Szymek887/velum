"""Wyniki analizy (rozdz. 7.1): ścieżki obiektów i segmenty mowy, usuwane po retencji.

Mapa masek (``frames_enc``) i transkrypcja (``words_enc``) są zaszyfrowane kluczem zadania
(WF-34), więc po zniszczeniu klucza są nieczytelne jeszcze przed usunięciem wierszy.
"""

import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    LargeBinary,
    String,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base
from app.models.job import pg_enum
from velum_engine.contract import Language, TrackCategory, TrackingState, TrackSource


class Track(Base):
    __tablename__ = "tracks"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    job_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"), index=True)
    category: Mapped[TrackCategory] = mapped_column(pg_enum(TrackCategory, "track_category"))
    frames_enc: Mapped[bytes] = mapped_column(LargeBinary)
    confidence: Mapped[float] = mapped_column(Float)
    is_reporter: Mapped[bool] = mapped_column(default=False)
    needs_review: Mapped[bool] = mapped_column(default=False)
    enabled: Mapped[bool] = mapped_column(default=True)
    source: Mapped[TrackSource] = mapped_column(
        pg_enum(TrackSource, "track_source"), default=TrackSource.AUTO
    )
    # Zakres klatek jawnie, żeby przegląd sortował i pokazywał ścieżki bez odszyfrowania
    # ramek (NF-09). ``None`` tylko dla ścieżek zapisanych przed M6.
    first_frame: Mapped[int | None] = mapped_column(Integer)
    last_frame: Mapped[int | None] = mapped_column(Integer)
    # Śledzenie zlecone przez redaktora (WF-25): stan, żądany zakres klatek (wydłużenie do
    # tyłu do ``tracking_first``, do przodu do ``tracking_last``), czy maska ma zostać do
    # granicy także po zgubieniu obiektu, i chwila zlecenia (identyfikuje zlecenie).
    tracking: Mapped[TrackingState | None] = mapped_column(pg_enum(TrackingState, "tracking_state"))
    tracking_first: Mapped[int | None] = mapped_column(Integer)
    tracking_last: Mapped[int | None] = mapped_column(Integer)
    tracking_hold: Mapped[bool] = mapped_column(Boolean, default=False)
    tracking_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Znak życia trwającego śledzenia (watchdog oznacza zamarłe śledzenie jako błąd).
    tracking_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class SpeechSegment(Base):
    __tablename__ = "speech_segments"
    __table_args__ = (CheckConstraint("start_ms <= end_ms", name="time_order"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    job_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"), index=True)
    speaker: Mapped[str] = mapped_column(String(64))
    is_reporter: Mapped[bool] = mapped_column(default=False)
    start_ms: Mapped[int]
    end_ms: Mapped[int]
    words_enc: Mapped[bytes] = mapped_column(LargeBinary)
    # Język rozpoznany w segmencie; brak dla segmentów zapisanych przed M5.
    language: Mapped[Language | None] = mapped_column(pg_enum(Language, "language"))
