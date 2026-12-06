"""Wysyłka pliku porcjami (WF-07), zanim powstanie z niego zadanie.

Porcje są szyfrowane kluczem wysyłki w chwili odbioru. Zadanie utworzone z wysyłki ma ten
sam identyfikator, więc opakowany klucz przechodzi do sejfu bez przeszyfrowania.
"""

import uuid
from datetime import datetime

from sqlalchemy import BigInteger, CheckConstraint, DateTime, ForeignKey, LargeBinary, String
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app import clock
from app.db import Base


class Upload(Base):
    __tablename__ = "uploads"
    __table_args__ = (
        CheckConstraint("size_bytes >= 1", name="size_positive"),
        CheckConstraint(
            "received_bytes >= 0 AND received_bytes <= size_bytes", name="received_range"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    filename: Mapped[str] = mapped_column(String(255))
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    received_bytes: Mapped[int] = mapped_column(BigInteger, default=0)
    wrapped_key: Mapped[bytes] = mapped_column(LargeBinary)
    # Parametry materiału (MediaInfo.to_json()) po udanej walidacji; wcześniej NULL.
    media: Mapped[dict | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: clock.utcnow()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: clock.utcnow(), index=True
    )
