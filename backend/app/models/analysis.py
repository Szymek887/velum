"""Wyniki analizy (rozdz. 7.1): ścieżki obiektów i segmenty mowy, usuwane po retencji.

Mapa masek (``frames_enc``) i transkrypcja (``words_enc``) są zaszyfrowane kluczem zadania
(WF-34), więc po zniszczeniu klucza są nieczytelne jeszcze przed usunięciem wierszy.
"""

import uuid

from sqlalchemy import BigInteger, CheckConstraint, Float, ForeignKey, LargeBinary, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base
from app.models.job import pg_enum
from velum_engine.contract import Language, TrackCategory, TrackSource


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
