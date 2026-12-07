"""Wysyłanie plików porcjami z możliwością wznowienia (WF-05, WF-07).

Każda porcja 1 MiB jest szyfrowana kluczem wysyłki w chwili odbioru (format pliku sejfu),
więc jawna treść nie trafia na dysk (rozdz. 7.2). Klient wysyła porcje od przesunięcia
podanego przez serwer; przerwany zapis jest odcinany przy kolejnej porcji. Gotowy, sprawdzony
plik staje się oryginałem zadania o tym samym identyfikatorze.
"""

import logging
import os
import shutil
import uuid
from datetime import datetime, timedelta
from pathlib import Path, PurePosixPath

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import audit, clock
from app.audit import Action
from app.config import get_settings
from app.crypto.keys import KeyProvider, get_key_provider
from app.models import Upload, User
from app.vault.service import ORIGINAL_NAME, Vault
from app.vault.stream import (
    CHUNK_SIZE,
    HEADER_BYTES,
    MAGIC,
    PREFIX_BYTES,
    SEALED_CHUNK,
    DecryptingReader,
    aad_for,
    seal_chunk,
)
from velum_engine.contract import MediaInfo
from velum_engine.media import MediaRejected, probe, validate

logger = logging.getLogger(__name__)

ALLOWED_EXTENSIONS = {".mp4", ".mov", ".mp3"}
UPLOAD_TTL = timedelta(hours=24)
PART_NAME = "original.enc.part"


class UploadError(Exception):
    def __init__(self, status: int, message: str) -> None:
        self.status = status
        self.message = message
        super().__init__(message)


def clean_filename(filename: str) -> str:
    """Sama nazwa pliku, bez katalogów (także ścieżek z Windows)."""
    return PurePosixPath(filename.replace("\\", "/")).name.strip()


class UploadStore:
    def __init__(self, db: Session, keys: KeyProvider, root: Path) -> None:
        self.db = db
        self.keys = keys
        self.root = root
        self.settings = get_settings()

    def _dir(self, upload_id: uuid.UUID) -> Path:
        return self.root / "uploads" / str(upload_id)

    def _part(self, upload_id: uuid.UUID) -> Path:
        return self._dir(upload_id) / PART_NAME

    def _key(self, upload: Upload) -> bytes:
        return self.keys.unwrap(upload.wrapped_key, upload.id)

    def create(self, owner: User, filename: str, size: int) -> Upload:
        name = clean_filename(filename)
        if not name or len(name) > 255:
            raise UploadError(422, "Nieprawidłowa nazwa pliku")
        if Path(name).suffix.lower() not in ALLOWED_EXTENSIONS:
            raise UploadError(422, "Nieobsługiwany format pliku. Dozwolone: MP4, MOV, MP3.")
        if size < 1:
            raise UploadError(422, "Plik jest pusty")
        if size > self.settings.max_upload_bytes:
            raise UploadError(413, "Plik jest za duży")
        # Liczą się także wysyłki sprawdzone, z których nie utworzono jeszcze zadania: zajmują
        # dysk tak samo jak niedokończone, a znikają dopiero po 24 h.
        open_count = self.db.scalar(
            select(func.count()).select_from(Upload).where(Upload.owner_id == owner.id)
        )
        if open_count >= self.settings.max_open_uploads:
            raise UploadError(429, "Za dużo rozpoczętych wysyłek")
        upload_id = uuid.uuid4()
        upload = Upload(
            id=upload_id,
            owner_id=owner.id,
            filename=name,
            size_bytes=size,
            received_bytes=0,
            wrapped_key=self.keys.wrap(os.urandom(32), upload_id),
        )
        part = self._part(upload_id)
        part.parent.mkdir(parents=True, exist_ok=True)
        part.write_bytes(MAGIC + os.urandom(PREFIX_BYTES))
        self.db.add(upload)
        self.db.commit()
        return upload

    def get(self, upload_id: uuid.UUID, owner: User, *, lock: bool = False) -> Upload:
        query = select(Upload).where(Upload.id == upload_id)
        if lock:
            # Wartości z chwili blokady (np. ``received_bytes``), nie z wcześniejszego odczytu.
            query = query.with_for_update().execution_options(populate_existing=True)
        upload = self.db.scalars(query).one_or_none()
        if upload is None or upload.owner_id != owner.id:
            raise UploadError(404, "Nie znaleziono wysyłki")
        return upload

    def append(self, upload_id: uuid.UUID, owner: User, offset: int, data: bytes) -> Upload:
        upload = self.get(upload_id, owner, lock=True)
        try:
            self._append_locked(upload, offset, data)
        except BaseException:
            self.db.rollback()
            raise
        upload.received_bytes = offset + len(data)
        upload.updated_at = clock.utcnow()
        self.db.commit()
        return upload

    def _append_locked(self, upload: Upload, offset: int, data: bytes) -> None:
        received, size = upload.received_bytes, upload.size_bytes
        if received == size:
            raise UploadError(409, "Plik został już wysłany w całości")
        if offset != received:
            raise UploadError(
                409, f"Nieprawidłowe przesunięcie porcji; serwer ma {received} B pliku"
            )
        end = offset + len(data)
        if not data or end > size:
            raise UploadError(422, "Porcja wykracza poza zadeklarowany rozmiar pliku")
        if len(data) % CHUNK_SIZE and end != size:
            raise UploadError(422, "Porcja musi być wielokrotnością 1 MiB (poza ostatnią)")
        key = self._key(upload)
        aad = aad_for(upload.id, ORIGINAL_NAME)
        with self._part(upload.id).open("r+b") as part:
            prefix = part.read(HEADER_BYTES)[len(MAGIC) :]
            # Odcina resztkę zapisu przerwanego przed zatwierdzeniem w bazie.
            part.truncate(HEADER_BYTES + (received // CHUNK_SIZE) * SEALED_CHUNK)
            part.seek(0, os.SEEK_END)
            for start in range(0, len(data), CHUNK_SIZE):
                piece = data[start : start + CHUNK_SIZE]
                position = offset + start
                last = position + len(piece) == size
                part.write(seal_chunk(key, prefix, aad, position // CHUNK_SIZE, last, piece))
            part.flush()
            os.fsync(part.fileno())

    def reader(self, upload: Upload) -> DecryptingReader:
        return DecryptingReader(
            self._key(upload), aad_for(upload.id, ORIGINAL_NAME), self._part(upload.id).open("rb")
        )

    def complete(self, upload_id: uuid.UUID, owner: User, *, ip: str | None) -> MediaInfo:
        """Sprawdza wgrany plik (WF-05); plik odrzucony jest od razu niszczony."""
        upload = self.get(upload_id, owner, lock=True)
        if upload.media is not None:
            return MediaInfo.from_json(upload.media)
        if upload.received_bytes < upload.size_bytes:
            raise UploadError(409, "Plik nie został wysłany w całości")
        try:
            with self.reader(upload) as reader:
                info = probe(reader)
            validate(info)
        except MediaRejected as rejected:
            audit.record(
                self.db,
                Action.UPLOAD_REJECTED,
                user_id=owner.id,
                ip=ip,
                object_type="upload",
                object_id=upload.id,
                details={"code": rejected.code},
            )
            self.discard(upload)
            raise UploadError(422, rejected.message) from None
        upload.media = info.to_json()
        upload.updated_at = clock.utcnow()
        self.db.commit()
        return info

    def discard(
        self,
        upload: Upload,
        *,
        reason: str | None = None,
        user_id: int | None = None,
        ip: str | None = None,
    ) -> None:
        """Usuwa wysyłkę: najpierw klucz (``commit``), potem plik.

        ``reason`` (``user`` albo ``expired``) dopisuje wpis audytu ``upload.deleted`` w tej
        samej transakcji; odrzucenie przy walidacji ma własny wpis ``upload.rejected``.
        """
        upload_id = upload.id
        if reason is not None:
            audit.record(
                self.db,
                Action.UPLOAD_DELETED,
                user_id=user_id,
                ip=ip,
                object_type="upload",
                object_id=upload_id,
                details={"reason": reason},
            )
        self.db.delete(upload)
        self.db.commit()
        shutil.rmtree(self._dir(upload_id), ignore_errors=True)

    def promote(self, upload: Upload, vault: Vault) -> None:
        """Przenosi sprawdzony plik do sejfu zadania o tym samym id (bez ``commit``).

        Po udanym ``commit`` wołający usuwa pusty katalog wysyłki (``finish_promote``),
        a po błędzie wycofuje transakcję i przenosi plik z powrotem (``undo_promote``).
        """
        vault.adopt_original(upload.id, upload.wrapped_key, self._part(upload.id))
        self.db.delete(upload)
        self.db.flush()

    def finish_promote(self, upload_id: uuid.UUID) -> None:
        shutil.rmtree(self._dir(upload_id), ignore_errors=True)

    def undo_promote(self, upload_id: uuid.UUID, vault: Vault) -> None:
        """Po ``rollback``: plik wraca do wysyłki, która znów istnieje w bazie."""
        vault.release_adopted(upload_id, self._part(upload_id))

    def sweep_stale(self, now: datetime) -> int:
        """Usuwa wysyłki bez aktywności od 24 h (porzucone albo niewykorzystane)."""
        deadline = now - UPLOAD_TTL
        candidates = list(self.db.scalars(select(Upload.id).where(Upload.updated_at <= deadline)))
        self.db.rollback()
        removed = 0
        for upload_id in candidates:
            upload = self.db.scalars(
                select(Upload)
                .where(Upload.id == upload_id, Upload.updated_at <= deadline)
                .with_for_update(skip_locked=True)
            ).one_or_none()
            if upload is None:
                self.db.rollback()
                continue
            self.discard(upload, reason="expired")
            removed += 1
        return removed


def get_upload_store(db: Session) -> UploadStore:
    return UploadStore(db, get_key_provider(), get_settings().data_dir)
