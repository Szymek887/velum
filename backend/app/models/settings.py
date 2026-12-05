"""Ustawienia systemowe retencji (WF-39), w jednym wierszu o id = 1."""

from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime
from sqlalchemy.orm import Mapped, mapped_column

from app import clock
from app.db import Base
from app.models.job import RETENTION_MAX_S, RETENTION_MIN_S

# Wartości początkowe: 3 dni (przykład z rozdz. 7.1) i 7 dni.
DEFAULT_RETENTION_S = 259_200
DEFAULT_MAX_RETENTION_S = RETENTION_MAX_S


class SystemSettings(Base):
    __tablename__ = "system_settings"
    __table_args__ = (
        CheckConstraint("id = 1", name="single_row"),
        CheckConstraint(
            f"{RETENTION_MIN_S} <= default_retention_s"
            " AND default_retention_s <= max_retention_s"
            f" AND max_retention_s <= {RETENTION_MAX_S}",
            name="retention_order",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False, default=1)
    default_retention_s: Mapped[int]
    max_retention_s: Mapped[int]
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: clock.utcnow(), onupdate=lambda: clock.utcnow()
    )
