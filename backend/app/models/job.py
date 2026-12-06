"""Zadanie przetwarzania (rozdz. 7.1), na razie w wersji minimalnej potrzebnej do retencji.

Pola dotyczące mediów i konfiguracji dochodzą w M3.
"""

import uuid
from datetime import datetime
from enum import StrEnum

from sqlalchemy import CheckConstraint, DateTime, Enum, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column

from app import clock
from app.crypto.keys import MASTER_KEY_ID
from app.db import Base

# Zakres retencji (WF-10, WF-39): od 5 s do 7 dni.
RETENTION_MIN_S = 5
RETENTION_MAX_S = 604_800


class JobType(StrEnum):
    PLIK = "plik"
    TRANSMISJA = "transmisja"


class JobStatus(StrEnum):
    W_KOLEJCE = "w_kolejce"
    ANALIZA = "analiza"
    DO_PRZEGLADU = "do_przegladu"
    ZATWIERDZONE = "zatwierdzone"
    ODRZUCONE = "odrzucone"
    EKSPORT = "eksport"
    GOTOWE = "gotowe"
    BLAD = "blad"
    WYGASLE = "wygasle"


def _values(enum: type[StrEnum]) -> list[str]:
    return [member.value for member in enum]


class Job(Base):
    __tablename__ = "jobs"
    __table_args__ = (
        CheckConstraint(
            f"retention_s BETWEEN {RETENTION_MIN_S} AND {RETENTION_MAX_S}",
            name="retention_range",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), index=True)
    type: Mapped[JobType] = mapped_column(Enum(JobType, name="job_type", values_callable=_values))
    status: Mapped[JobStatus] = mapped_column(
        Enum(JobStatus, name="job_status", values_callable=_values),
        default=JobStatus.W_KOLEJCE,
        index=True,
    )
    retention_s: Mapped[int]
    # Wersja klucza głównego, którym opakowano klucz zadania (rotacja klucza głównego).
    key_id: Mapped[str] = mapped_column(String(32), default=MASTER_KEY_ID)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: clock.utcnow()
    )
    analyzed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
