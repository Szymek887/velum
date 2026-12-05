"""Konto użytkownika i role (WF-02, rozdz. 7.1)."""

from datetime import datetime
from enum import StrEnum

from sqlalchemy import BigInteger, CheckConstraint, DateTime, Enum, LargeBinary, String
from sqlalchemy.orm import Mapped, mapped_column

from app import clock
from app.db import Base


class Role(StrEnum):
    OPERATOR = "operator"
    REDAKTOR = "redaktor"
    ADMIN = "admin"
    IOD = "iod"


class User(Base):
    __tablename__ = "users"
    __table_args__ = (CheckConstraint("login = lower(login)", name="login_lowercase"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    login: Mapped[str] = mapped_column(String(64), unique=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    # Sekret TOTP zaszyfrowany AES-256-GCM (app.security.fields).
    totp_secret: Mapped[bytes | None] = mapped_column(LargeBinary)
    totp_confirmed: Mapped[bool] = mapped_column(default=False)
    # Krok czasu ostatnio użytego kodu TOTP (ochrona przed powtórzeniem).
    totp_last_step: Mapped[int | None] = mapped_column(BigInteger)
    role: Mapped[Role] = mapped_column(
        Enum(Role, name="role", values_callable=lambda roles: [r.value for r in roles])
    )
    active: Mapped[bool] = mapped_column(default=True)
    must_change_password: Mapped[bool] = mapped_column(default=True)
    failed_attempts: Mapped[int] = mapped_column(default=0)
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: clock.utcnow()
    )
