"""Zadanie przetwarzania (rozdz. 7.1), na razie w wersji minimalnej potrzebnej do retencji.

Pola dotyczące mediów i konfiguracji dochodzą w M3.
"""

import uuid
from datetime import datetime
from enum import StrEnum

from sqlalchemy import Boolean, CheckConstraint, DateTime, Enum, Float, ForeignKey, Integer, String
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app import clock
from app.crypto.keys import MASTER_KEY_ID
from app.db import Base
from velum_engine.contract import (
    AudioCodec,
    AudioRedaction,
    Category,
    Container,
    JobConfig,
    Language,
    MaskStyle,
    VideoCodec,
)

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


def pg_enum(enum: type[StrEnum], name: str) -> Enum:
    """Typ ``ENUM`` PostgreSQL z wartościami (nie nazwami) członków enumu."""
    return Enum(enum, name=name, values_callable=_values)


CATEGORY_VALUES = ", ".join(f"'{c.value}'" for c in Category)


class Job(Base):
    __tablename__ = "jobs"
    __table_args__ = (
        CheckConstraint(
            f"retention_s BETWEEN {RETENTION_MIN_S} AND {RETENTION_MAX_S}",
            name="retention_range",
        ),
        CheckConstraint("cardinality(categories) >= 1", name="categories_not_empty"),
        CheckConstraint(
            f"categories <@ ARRAY[{CATEGORY_VALUES}]::varchar[]", name="categories_known"
        ),
        CheckConstraint("progress >= 0 AND progress <= 1", name="progress_range"),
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

    # Partia do 10 plików ze wspólną konfiguracją (WF-06).
    batch_id: Mapped[uuid.UUID | None] = mapped_column(index=True)
    # Nazwa pliku bez ścieżki (albo adres RTSP w M8).
    source: Mapped[str] = mapped_column(String(255))
    # Parametry odczytane z pliku (WF-05); brak dla transmisji.
    container: Mapped[Container | None] = mapped_column(pg_enum(Container, "container"))
    video_codec: Mapped[VideoCodec | None] = mapped_column(pg_enum(VideoCodec, "video_codec"))
    audio_codec: Mapped[AudioCodec | None] = mapped_column(pg_enum(AudioCodec, "audio_codec"))
    width: Mapped[int | None]
    height: Mapped[int | None]
    duration_s: Mapped[int | None]
    # Pełny opis materiału (MediaInfo.to_json()), potrzebny do analizy i renderu.
    media: Mapped[dict | None] = mapped_column(JSONB)
    # Konfiguracja zadania (WF-08, WF-09, WF-17, WF-20).
    categories: Mapped[list[str]] = mapped_column(
        ARRAY(String(16)), default=lambda: [c.value for c in Category]
    )
    text_strict_mode: Mapped[bool] = mapped_column(Boolean, default=False)
    language: Mapped[Language] = mapped_column(pg_enum(Language, "language"), default=Language.AUTO)
    reporter_ids: Mapped[list[int]] = mapped_column(ARRAY(Integer), default=list)
    mask_style: Mapped[MaskStyle] = mapped_column(
        pg_enum(MaskStyle, "mask_style"), default=MaskStyle.WYPELNIENIE
    )
    audio_redaction: Mapped[AudioRedaction] = mapped_column(
        pg_enum(AudioRedaction, "audio_redaction"), default=AudioRedaction.BIP
    )
    # Postęp (WF-11) i ponawianie po awarii workera (NF-19).
    progress: Mapped[float] = mapped_column(Float, default=0.0)
    eta_s: Mapped[int | None]
    error: Mapped[str | None] = mapped_column(String(255))
    # Numer zlecenia: rośnie przy każdym ponowieniu i zatwierdzeniu, unieważnia stare wiadomości.
    attempt: Mapped[int] = mapped_column(Integer, default=0)
    # Numer próby bieżącego etapu (analiza albo render); limit ponowień liczy się osobno
    # dla każdego etapu, więc ponowiona analiza nie odbiera prób renderowi.
    stage_attempt: Mapped[int] = mapped_column(Integer, default=0)
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Przegląd (M6): liczba korekt redaktora (statystyki, WF-40) i wersje podglądów.
    corrections: Mapped[int] = mapped_column(Integer, default=0)
    # Rośnie przy każdej korekcie; podgląd wyniku jest aktualny, gdy ma tę samą wersję.
    preview_version: Mapped[int] = mapped_column(Integer, default=0)
    preview_original: Mapped[bool] = mapped_column(Boolean, default=False)
    preview_result_version: Mapped[int | None] = mapped_column(Integer)
    preview_error: Mapped[str | None] = mapped_column(String(255))

    def config(self) -> JobConfig:
        return JobConfig(
            categories=frozenset(Category(c) for c in self.categories),
            text_strict_mode=self.text_strict_mode,
            language=self.language,
            reporter_ids=tuple(self.reporter_ids),
            mask_style=self.mask_style,
            audio_redaction=self.audio_redaction,
        )
