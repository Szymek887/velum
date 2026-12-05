"""Wpis sejfu (rozdz. 7.1): opakowany klucz zadania i opis zaszyfrowanego oryginału.

Usunięcie wiersza niszczy klucz zadania, więc oryginał i dane pośrednie stają się
nieczytelne (crypto-shredding, NF-14).
"""

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, LargeBinary, String
from sqlalchemy.orm import Mapped, mapped_column

from app import clock
from app.db import Base

ALGORITHM = "AES-256-GCM"


class VaultEntry(Base):
    __tablename__ = "vault_entries"
    __table_args__ = (CheckConstraint(f"algorithm = '{ALGORITHM}'", name="algorithm_fixed"),)

    job_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("jobs.id", ondelete="CASCADE"), primary_key=True
    )
    # Ścieżka zaszyfrowanego oryginału względem katalogu danych.
    encrypted_blob_path: Mapped[str | None] = mapped_column(String(255))
    # Losowy prefiks nonce oryginału.
    iv: Mapped[bytes | None] = mapped_column(LargeBinary)
    # Tag GCM ostatniej porcji oryginału.
    auth_tag: Mapped[bytes | None] = mapped_column(LargeBinary)
    wrapped_key: Mapped[bytes] = mapped_column(LargeBinary)
    algorithm: Mapped[str] = mapped_column(String(16), default=ALGORITHM)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: clock.utcnow()
    )
