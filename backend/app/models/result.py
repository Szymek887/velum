"""Plik wynikowy (rozdz. 7.1): bez danych osobowych, nie podlega retencji (WF-26, WF-37)."""

import uuid
from datetime import datetime

from sqlalchemy import BigInteger, DateTime, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column

from app import clock
from app.db import Base
from app.models.job import pg_enum
from velum_engine.contract import AudioCodec, Container, VideoCodec


class ResultFile(Base):
    __tablename__ = "result_files"

    job_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("jobs.id", ondelete="CASCADE"), primary_key=True
    )
    # Ścieżka względem katalogu danych.
    path: Mapped[str] = mapped_column(String(512))
    filename: Mapped[str] = mapped_column(String(255))
    container: Mapped[Container] = mapped_column(pg_enum(Container, "container"))
    video_codec: Mapped[VideoCodec] = mapped_column(pg_enum(VideoCodec, "video_codec"))
    audio_codec: Mapped[AudioCodec | None] = mapped_column(pg_enum(AudioCodec, "audio_codec"))
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    # Napisy SRT wyniku (względem katalogu danych); obok leży transkrypcja TXT. Brak, gdy
    # zadanie nie obejmowało mowy.
    subtitles_path: Mapped[str | None] = mapped_column(String(512))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: clock.utcnow()
    )
