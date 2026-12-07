"""Profile reporterów (WF-42): zakładanie i usuwanie przez administratora, lista do wyboru
w konfiguracji zadania (WF-09).

Zdjęcia przychodzą jako base64 w JSON-ie i są przetwarzane tylko w pamięci: Starlette zapisuje
części formularza multipart większe niż 1 MiB do pliku tymczasowego, a zdjęcia nie mogą
zostać na dysku. Po wyliczeniu wektorów zdjęcia są porzucane.
"""

import base64
import binascii
import math
from collections.abc import Callable
from datetime import datetime
from typing import Annotated

import numpy as np
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import audit, reporters
from app.audit import Action
from app.config import get_settings
from app.crypto.keys import get_key_provider
from app.db import get_db
from app.deps import client_ip, require_roles
from app.models import ReporterProfile, Role, User
from app.models.reporter import MAX_PHOTOS, MIN_PHOTOS

router = APIRouter(prefix="/api/reporters", tags=["reporters"])

MAX_PHOTO_BYTES = 5 * 1024 * 1024
# Najdłuższy tekst base64 zdjęcia o dozwolonym rozmiarze (sprawdzany przed dekodowaniem).
MAX_PHOTO_B64 = 4 * math.ceil(MAX_PHOTO_BYTES / 3)
NOT_FOUND = "Nie ma takiego profilu"

DbSession = Annotated[Session, Depends(get_db)]
Admin = Annotated[User, Depends(require_roles(Role.ADMIN))]
Anyone = Annotated[User, Depends(require_roles(Role.ADMIN, Role.REDAKTOR, Role.OPERATOR))]
Embedder = Callable[[bytes], np.ndarray]


def get_photo_embedder() -> Embedder:
    from velum_engine.vision.faces import embed_photo

    settings = get_settings().vision_settings()
    return lambda image: embed_photo(settings, image)


class ReporterCreate(BaseModel):
    name: str
    photos: list[str]

    @field_validator("name")
    @classmethod
    def _name(cls, value: str) -> str:
        name = value.strip()
        if not 1 <= len(name) <= 128:
            raise ValueError("Nazwa profilu: od 1 do 128 znaków")
        return name


class ReporterOut(BaseModel):
    id: int
    name: str
    has_voice: bool


class ReporterCreated(ReporterOut):
    photo_count: int
    created_at: datetime


def _unprocessable(detail: str) -> HTTPException:
    return HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail)


def _decode(photos: list[str]) -> list[bytes]:
    if len(photos) < MIN_PHOTOS:
        raise _unprocessable(f"Profil wymaga co najmniej {MIN_PHOTOS} zdjęć twarzy")
    if len(photos) > MAX_PHOTOS:
        raise _unprocessable(f"Profil może mieć najwyżej {MAX_PHOTOS} zdjęć")
    decoded = []
    for number, text in enumerate(photos, start=1):
        too_big = _unprocessable(f"Zdjęcie {number} jest większe niż 5 MB")
        if len(text) > MAX_PHOTO_B64:
            raise too_big
        try:
            data = base64.b64decode(text, validate=True)
        except (binascii.Error, ValueError):
            raise _unprocessable(
                f"Zdjęcie {number} nie jest poprawnie zakodowane (base64)"
            ) from None
        if len(data) > MAX_PHOTO_BYTES:
            raise too_big
        decoded.append(data)
    return decoded


def _embed_all(embed: Embedder, photos: list[bytes]) -> np.ndarray:
    vectors = []
    for number, photo in enumerate(photos, start=1):
        try:
            vectors.append(embed(photo))
        except ValueError as error:
            message = str(error)
            raise _unprocessable(f"Zdjęcie {number}: {message[:1].lower()}{message[1:]}") from None
    return np.stack(vectors)


@router.post("", status_code=status.HTTP_201_CREATED)
def create_reporter(
    body: ReporterCreate,
    request: Request,
    admin: Admin,
    db: DbSession,
    embed: Annotated[Embedder, Depends(get_photo_embedder)],
) -> ReporterCreated:
    photos = _decode(body.photos)
    # Funkcja synchroniczna: FastAPI wywołuje ją w puli wątków, więc detekcja twarzy (sekundy)
    # nie blokuje pętli zdarzeń.
    vectors = _embed_all(embed, photos)
    del photos
    profile = reporters.create(
        db, get_key_provider(), name=body.name, embeddings=vectors, created_by=admin
    )
    # Bez nazwy profilu w szczegółach: to imię i nazwisko reportera (WF-43).
    audit.record(
        db,
        Action.REPORTER_CREATED,
        user_id=admin.id,
        ip=client_ip(request),
        object_type="reporter",
        object_id=profile.id,
        details={"photos": profile.photo_count},
    )
    db.commit()
    return ReporterCreated(
        id=profile.id,
        name=profile.name,
        has_voice=False,
        photo_count=profile.photo_count,
        created_at=profile.created_at,
    )


@router.get("")
def list_reporters(_user: Anyone, db: DbSession) -> list[ReporterOut]:
    rows = db.scalars(select(ReporterProfile).order_by(ReporterProfile.name, ReporterProfile.id))
    return [ReporterOut(id=p.id, name=p.name, has_voice=p.voice_enc is not None) for p in rows]


@router.delete("/{profile_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_reporter(profile_id: int, request: Request, admin: Admin, db: DbSession) -> Response:
    if not reporters.delete(db, profile_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, NOT_FOUND)
    audit.record(
        db,
        Action.REPORTER_DELETED,
        user_id=admin.id,
        ip=client_ip(request),
        object_type="reporter",
        object_id=profile_id,
    )
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
