"""Fabryki obiektów i pomocnicze kroki logowania do testów API."""

from typing import Any

import pyotp
from sqlalchemy.orm import Session

from app import clock
from app.models import Job, JobStatus, JobType, Role, User
from app.models.settings import DEFAULT_RETENTION_S
from app.security import fields, passwords
from velum_engine.contract import AudioCodec, Container, VideoCodec

PASSWORD = "poprawne-haslo-123"
TOTP_SECRET = "JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP"


def make_user(
    db: Session,
    *,
    login: str,
    role: Role,
    password: str = PASSWORD,
    totp_secret: str | None = TOTP_SECRET,
    must_change_password: bool = False,
    active: bool = True,
) -> User:
    user = User(
        login=login,
        password_hash=passwords.hash_password(password),
        role=role,
        totp_confirmed=totp_secret is not None,
        must_change_password=must_change_password,
        active=active,
    )
    db.add(user)
    # Szyfrogram sekretu jest powiązany z identyfikatorem wiersza, więc najpierw zapis.
    db.flush()
    if totp_secret:
        user.totp_secret = fields.encrypt(totp_secret, fields.totp_context(user.id))
    db.commit()
    return user


def make_job(
    db: Session,
    *,
    owner: User,
    status: JobStatus = JobStatus.W_KOLEJCE,
    retention_s: int = DEFAULT_RETENTION_S,
    job_type: JobType = JobType.PLIK,
    **overrides: Any,
) -> Job:
    """Zadanie z materiałem MP4 1280×720; ``overrides`` nadpisuje dowolne pola (np. czasy)."""
    values: dict[str, Any] = {
        "source": "nagranie.mp4",
        "container": Container.MP4,
        "video_codec": VideoCodec.H264,
        "audio_codec": AudioCodec.AAC,
        "width": 1280,
        "height": 720,
        "duration_s": 10,
        **overrides,
    }
    job = Job(owner_id=owner.id, type=job_type, status=status, retention_s=retention_s, **values)
    db.add(job)
    db.commit()
    return job


def totp_code(secret: str = TOTP_SECRET) -> str:
    return pyotp.TOTP(secret).at(clock.utcnow())


def log_in(client, login: str, password: str = PASSWORD, secret: str = TOTP_SECRET):
    """Pełne logowanie: hasło, potem kod TOTP. Zwraca odpowiedź drugiego kroku."""
    first = client.post("/api/auth/login", json={"login": login, "password": password})
    assert first.status_code == 200, first.text
    return client.post("/api/auth/totp", json={"code": totp_code(secret)})
