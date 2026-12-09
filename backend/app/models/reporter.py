"""Profil reportera (WF-42): tylko zaszyfrowane wektory cech, bez zdjęć i nagrań."""

from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Integer, LargeBinary, String
from sqlalchemy.orm import Mapped, mapped_column

from app import clock
from app.db import Base

MIN_PHOTOS = 3
MAX_PHOTOS = 10


class ReporterProfile(Base):
    __tablename__ = "reporter_profiles"
    __table_args__ = (
        CheckConstraint("char_length(name) BETWEEN 1 AND 128", name="name_length"),
        CheckConstraint(f"photo_count >= {MIN_PHOTOS}", name="photo_count"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(128))
    photo_count: Mapped[int] = mapped_column(Integer)
    # Wektory ArcFace zdjęć (``n × 512``, float32), szyfrogram z AAD = id profilu.
    face_enc: Mapped[bytes] = mapped_column(LargeBinary)
    # Wektor głosu z próbki (M5); bez niego profilu nie można użyć w zadaniu MP3 (WF-09).
    voice_enc: Mapped[bytes | None] = mapped_column(LargeBinary)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: clock.utcnow()
    )
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
