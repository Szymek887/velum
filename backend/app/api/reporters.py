"""Profile reporterów (WF-42): zakładanie i usuwanie przez administratora, lista do wyboru
w konfiguracji zadania (WF-09).

Zdjęcia i próbka głosu (WAV, MP3, M4A) przychodzą jako base64 w JSON-ie i są przetwarzane
tylko w pamięci: Starlette zapisuje części formularza multipart większe niż 1 MiB do pliku
tymczasowego, a te dane nie mogą zostać na dysku. Po wyliczeniu wektorów są porzucane.

Treść żądania (do ok. 98 MB) jest czytana dopiero po sprawdzeniu uprawnień: FastAPI wczytuje
i parsuje parametr ``body`` przed zależnościami, więc endpoint nie ma takiego parametru, tylko
czyta strumień sam, z limitem.
"""

import base64
import binascii
import io
import math
from collections.abc import Callable
from datetime import datetime
from functools import lru_cache
from typing import Annotated

import av
import numpy as np
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.concurrency import run_in_threadpool
from fastapi.exceptions import RequestValidationError
from pydantic import BaseModel, ValidationError, field_validator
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
from velum_engine.audio.signal import AudioTooLong, load_mono

router = APIRouter(prefix="/api/reporters", tags=["reporters"])

MAX_PHOTO_BYTES = 5 * 1024 * 1024
# Najdłuższy tekst base64 zdjęcia o dozwolonym rozmiarze (sprawdzany przed dekodowaniem).
MAX_PHOTO_B64 = 4 * math.ceil(MAX_PHOTO_BYTES / 3)
MAX_VOICE_BYTES = 20 * 1024 * 1024
MAX_VOICE_B64 = 4 * math.ceil(MAX_VOICE_BYTES / 3)
MAX_VOICE_SECONDS = 10 * 60
# Najmniej mowy (według VAD) w próbce głosu, żeby wektor był wiarygodny (WF-42).
MIN_SPEECH_SECONDS = 30
# Kontenery, które PyAV podaje dla WAV, MP3 i M4A/AAC (``mov,mp4,m4a,3gp,3g2,mj2``).
VOICE_CONTAINERS = frozenset({"wav", "mp3", "mov", "mp4", "m4a"})
# Zapas na nazwę i składnię JSON.
JSON_OVERHEAD = 64 * 1024
MAX_VOICE_BODY_BYTES = MAX_VOICE_B64 + JSON_OVERHEAD
# Największa treść żądania: komplet zdjęć i próbka głosu w base64.
MAX_BODY_BYTES = MAX_PHOTOS * MAX_PHOTO_B64 + MAX_VOICE_B64 + JSON_OVERHEAD
VOICE_TOO_BIG = "Próbka głosu jest za duża (maks. 20 MB)"
VOICE_TOO_LONG = "Próbka głosu jest za długa (maks. 10 min)"
NOT_FOUND = "Nie ma takiego profilu"
TOO_LARGE = "Treść żądania jest za duża"

DbSession = Annotated[Session, Depends(get_db)]
Admin = Annotated[User, Depends(require_roles(Role.ADMIN))]
Anyone = Annotated[User, Depends(require_roles(Role.ADMIN, Role.REDAKTOR, Role.OPERATOR))]
Embedder = Callable[[bytes], np.ndarray]
VoiceEmbedder = Callable[[np.ndarray], tuple[np.ndarray, float]]


def get_photo_embedder() -> Embedder:
    from velum_engine.vision.faces import embed_photo

    settings = get_settings().vision_settings()
    return lambda image: embed_photo(settings, image)


@lru_cache(maxsize=1)
def _voice_embedder() -> VoiceEmbedder:
    from velum_engine.audio.voice import VoiceEmbedder as Ecapa

    # Ten sam embedder i te same ustawienia co w analizie zadania: wektory profilu i zadania
    # są porównywalne.
    return Ecapa(get_settings().audio_settings()).embed_sample


def get_voice_embedder() -> VoiceEmbedder:
    """Model głosu (ECAPA, ok. 80 MB, PyTorch) ładowany przy pierwszej próbce, a nie przy
    starcie API ani przy rozwiązywaniu zależności: profil bez próbki go nie potrzebuje, a bez
    plików modelu nie może przez niego kończyć się błędem 500."""

    def embed(mono: np.ndarray) -> tuple[np.ndarray, float]:
        return _voice_embedder()(mono)

    return embed


class ReporterCreate(BaseModel):
    name: str
    photos: list[str]
    voice: str | None = None

    @field_validator("name")
    @classmethod
    def _name(cls, value: str) -> str:
        name = value.strip()
        if not 1 <= len(name) <= 128:
            raise ValueError("Nazwa profilu: od 1 do 128 znaków")
        return name


class VoiceUpload(BaseModel):
    voice: str


class ReporterOut(BaseModel):
    id: int
    name: str
    has_voice: bool
    photo_count: int
    created_at: datetime


class ReporterCreated(ReporterOut):
    pass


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


def _header_seconds(container: av.container.InputContainer) -> float | None:
    return container.duration / av.time_base if container.duration else None


def _decode_voice(text: str) -> np.ndarray:
    """Próbka głosu z base64 jako mono 16 kHz; wszystko w pamięci (PyAV z ``BytesIO``)."""
    too_big = _unprocessable(VOICE_TOO_BIG)
    if len(text) > MAX_VOICE_B64:
        raise too_big
    try:
        data = base64.b64decode(text, validate=True)
    except (binascii.Error, ValueError):
        raise _unprocessable("Próbka głosu nie jest poprawnie zakodowana (base64)") from None
    if len(data) > MAX_VOICE_BYTES:
        raise too_big
    unsupported = _unprocessable("Nieobsługiwany format próbki głosu (WAV, MP3, M4A)")
    too_long = _unprocessable(VOICE_TOO_LONG)
    try:
        with av.open(io.BytesIO(data)) as container:
            formats = set(container.format.name.split(","))
            if not formats & VOICE_CONTAINERS or not container.streams.audio:
                raise unsupported
            # Czas z nagłówka pozwala odrzucić zbyt długą próbkę bez dekodowania.
            seconds = _header_seconds(container)
            if seconds is not None and seconds > MAX_VOICE_SECONDS:
                raise too_long
        # Nagłówek bywa bez czasu (albo kłamie), więc dekodowanie ma własny limit.
        mono = load_mono(io.BytesIO(data), max_seconds=MAX_VOICE_SECONDS)
    except AudioTooLong:
        raise too_long from None
    except (av.error.FFmpegError, ValueError, IndexError):
        raise unsupported from None
    if len(mono) == 0:
        raise unsupported
    return mono


def _embed_voice(embed: VoiceEmbedder, mono: np.ndarray) -> tuple[np.ndarray, int]:
    too_short = _unprocessable(
        f"Próbka głosu musi zawierać co najmniej {MIN_SPEECH_SECONDS} s mowy"
    )
    try:
        vector, speech_s = embed(mono)
    except ValueError:
        raise too_short from None
    if speech_s < MIN_SPEECH_SECONDS:
        raise too_short
    return vector, int(speech_s)


async def _read_body[M: BaseModel](request: Request, model: type[M], limit: int) -> M:
    """Treść żądania z limitem ``limit``, sprawdzana jak parametr ``body``."""
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > limit:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, TOO_LARGE)
    raw = bytearray()
    async for chunk in request.stream():
        raw += chunk
        if len(raw) > limit:
            raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, TOO_LARGE)
    try:
        return model.model_validate_json(bytes(raw))
    except ValidationError as error:
        raise RequestValidationError(error.errors(include_url=False)) from None


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {"application/json": {"schema": ReporterCreate.model_json_schema()}},
        }
    },
)
async def create_reporter(
    request: Request,
    admin: Admin,
    db: DbSession,
    embed: Annotated[Embedder, Depends(get_photo_embedder)],
    embed_voice: Annotated[VoiceEmbedder, Depends(get_voice_embedder)],
) -> ReporterCreated:
    # Zależności (sesja, rola) są już sprawdzone; dopiero teraz treść żądania.
    body = await _read_body(request, ReporterCreate, MAX_BODY_BYTES)
    # Dekodowanie, detekcja twarzy (sekundy) i zapis w puli wątków, poza pętlą zdarzeń.
    return await run_in_threadpool(_create, body, request, admin, db, embed, embed_voice)


def _create(
    body: ReporterCreate,
    request: Request,
    admin: User,
    db: Session,
    embed: Embedder,
    embed_voice: VoiceEmbedder,
) -> ReporterCreated:
    photos = _decode(body.photos)
    # Tanie sprawdzenia próbki (format, rozmiar, długość) przed liczeniem wektorów twarzy.
    mono = None if body.voice is None else _decode_voice(body.voice)
    vectors = _embed_all(embed, photos)
    del photos
    voice = None if mono is None else _embed_voice(embed_voice, mono)
    del mono
    profile = reporters.create(
        db, get_key_provider(), name=body.name, embeddings=vectors, created_by=admin
    )
    if voice is not None:
        reporters.set_voice(db, get_key_provider(), profile, voice[0])
        _audit_voice(db, request, admin, profile.id, voice[1])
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
        has_voice=voice is not None,
        photo_count=profile.photo_count,
        created_at=profile.created_at,
    )


def _audit_voice(db: Session, request: Request, admin: User, profile_id: int, speech_s: int):
    # Bez nazwy profilu w szczegółach (WF-43).
    audit.record(
        db,
        Action.REPORTER_VOICE_SET,
        user_id=admin.id,
        ip=client_ip(request),
        object_type="reporter",
        object_id=profile_id,
        details={"speech_s": speech_s},
    )


@router.put(
    "/{profile_id}/voice",
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {"application/json": {"schema": VoiceUpload.model_json_schema()}},
        }
    },
)
async def put_voice(
    profile_id: int,
    request: Request,
    admin: Admin,
    db: DbSession,
    embed_voice: Annotated[VoiceEmbedder, Depends(get_voice_embedder)],
) -> ReporterOut:
    body = await _read_body(request, VoiceUpload, MAX_VOICE_BODY_BYTES)
    return await run_in_threadpool(_set_voice, profile_id, body, request, admin, db, embed_voice)


def _set_voice(
    profile_id: int,
    body: VoiceUpload,
    request: Request,
    admin: User,
    db: Session,
    embed_voice: VoiceEmbedder,
) -> ReporterOut:
    profile = db.get(ReporterProfile, profile_id)
    if profile is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, NOT_FOUND)
    vector, speech_s = _embed_voice(embed_voice, _decode_voice(body.voice))
    reporters.set_voice(db, get_key_provider(), profile, vector)
    _audit_voice(db, request, admin, profile.id, speech_s)
    db.commit()
    return ReporterOut(
        id=profile.id,
        name=profile.name,
        has_voice=True,
        photo_count=profile.photo_count,
        created_at=profile.created_at,
    )


@router.get("")
def list_reporters(_user: Anyone, db: DbSession) -> list[ReporterOut]:
    rows = db.scalars(select(ReporterProfile).order_by(ReporterProfile.name, ReporterProfile.id))
    return [
        ReporterOut(
            id=p.id,
            name=p.name,
            has_voice=p.voice_enc is not None,
            photo_count=p.photo_count,
            created_at=p.created_at,
        )
        for p in rows
    ]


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
