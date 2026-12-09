"""Usługa sejfu: zaszyfrowany oryginał i dane pośrednie zadania (WF-34, NF-10, NF-14).

Każde zadanie ma własny losowy klucz, przechowywany w ``VaultEntry`` tylko w postaci
opakowanej kluczem wyprowadzonym z klucza głównego. Pliki leżą w ``root/vault/<job_id>/``.
Usunięcie wpisu niszczy klucz, więc pliki stają się nieczytelne (crypto-shredding).
"""

import logging
import os
import re
import shutil
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import BinaryIO

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.crypto.keys import KeyProvider, get_key_provider
from app.models import Job, VaultEntry
from app.vault.stream import (
    HEADER_BYTES,
    MAGIC,
    TAG_BYTES,
    DecryptingReader,
    SealedWriter,
    aad_for,
    decrypt_stream,
    encrypt_stream,
    plaintext_size,
)

logger = logging.getLogger(__name__)

ORIGINAL_NAME = "original"
BLOB_NAME = re.compile(r"[a-z0-9_-]{1,64}")
# Katalog bez wpisu sejfu może należeć do zadania, którego wpis nie jest jeszcze
# zatwierdzony w innej transakcji. Sprzątamy tylko katalogi starsze niż ten wiek.
ORPHAN_MIN_AGE_S = 3600
# Format szyfrogramu danych pośrednich w bazie: bajt wersji, nonce 12 B, szyfrogram z tagiem.
SEAL_VERSION = b"\x01"
SEAL_NONCE_BYTES = 12


class VaultNotFoundError(LookupError):
    """Zadanie nie ma sejfu (nigdy nie miało albo dane zostały usunięte)."""


def _validate_blob_name(name: str) -> None:
    if not BLOB_NAME.fullmatch(name):
        raise ValueError("Nieprawidłowa nazwa danych pośrednich")


class Vault:
    def __init__(self, db: Session, keys: KeyProvider, root: Path) -> None:
        self.db = db
        self.keys = keys
        self.root = root

    def _job_dir(self, job_id: uuid.UUID) -> Path:
        return self.root / "vault" / str(job_id)

    def _entry(self, job_id: uuid.UUID) -> VaultEntry:
        entry = self.db.get(VaultEntry, job_id)
        if entry is None:
            raise VaultNotFoundError("Brak danych zadania w sejfie")
        return entry

    def _key(self, entry: VaultEntry) -> bytes:
        return self.keys.unwrap(entry.wrapped_key, entry.job_id)

    def _write(
        self, entry: VaultEntry, path: Path, aad: bytes, src: BinaryIO
    ) -> tuple[bytes, bytes]:
        """Szyfruje do pliku ``.part`` i podmienia go atomowo; jawna treść nie trafia na dysk."""
        path.parent.mkdir(parents=True, exist_ok=True)
        part = path.with_name(path.name + ".part")
        try:
            with part.open("wb") as dst:
                result = encrypt_stream(self._key(entry), aad, src, dst)
                dst.flush()
                os.fsync(dst.fileno())
            os.replace(part, path)
        except BaseException:
            part.unlink(missing_ok=True)
            raise
        return result

    def _read(self, entry: VaultEntry, path: Path, aad: bytes) -> Iterator[bytes]:
        key = self._key(entry)
        if not path.is_file():
            raise VaultNotFoundError("Brak pliku w sejfie")

        def chunks() -> Iterator[bytes]:
            with path.open("rb") as src:
                yield from decrypt_stream(key, aad, src)

        return chunks()

    def create(self, job: Job) -> VaultEntry:
        if job.id is None:
            self.db.flush()
        if self.db.get(VaultEntry, job.id) is not None:
            raise ValueError("Sejf zadania już istnieje")
        data_key = os.urandom(32)
        entry = VaultEntry(
            job_id=job.id,
            wrapped_key=self.keys.wrap(data_key, job.id),
            expires_at=job.expires_at,
        )
        job.key_id = self.keys.key_id
        self.db.add(entry)
        self.db.flush()
        return entry

    def write_original(self, job_id: uuid.UUID, src: BinaryIO) -> VaultEntry:
        entry = self._entry(job_id)
        path = self._job_dir(job_id) / f"{ORIGINAL_NAME}.enc"
        prefix, tag = self._write(entry, path, aad_for(job_id, ORIGINAL_NAME), src)
        entry.encrypted_blob_path = path.relative_to(self.root).as_posix()
        entry.iv = prefix
        entry.auth_tag = tag
        self.db.flush()
        return entry

    def open_original(self, job_id: uuid.UUID) -> Iterator[bytes]:
        entry = self._entry(job_id)
        if entry.encrypted_blob_path is None:
            raise VaultNotFoundError("Brak oryginału w sejfie")
        path = self.root / entry.encrypted_blob_path
        return self._read(entry, path, aad_for(job_id, ORIGINAL_NAME))

    def original_reader(self, job_id: uuid.UUID) -> DecryptingReader:
        """Oryginał do odczytu z losowym dostępem (np. przez PyAV), bez jawnej kopii na dysku."""
        entry = self._entry(job_id)
        if entry.encrypted_blob_path is None:
            raise VaultNotFoundError("Brak oryginału w sejfie")
        path = self.root / entry.encrypted_blob_path
        if not path.is_file():
            raise VaultNotFoundError("Brak pliku w sejfie")
        return DecryptingReader(self._key(entry), aad_for(job_id, ORIGINAL_NAME), path.open("rb"))

    def adopt_original(self, job_id: uuid.UUID, wrapped_key: bytes, src_path: Path) -> VaultEntry:
        """Przejmuje gotowy zaszyfrowany plik (np. z wysyłki) razem z jego opakowanym kluczem.

        Klucz musi być opakowany z ``job_id`` jako AAD, a plik zaszyfrowany z AAD oryginału.
        Plik jest przenoszony do katalogu zadania; ``commit`` należy do wołającego.
        """
        if self.db.get(VaultEntry, job_id) is not None:
            raise ValueError("Sejf zadania już istnieje")
        with src_path.open("rb") as src:
            header = src.read(HEADER_BYTES)
            src.seek(-TAG_BYTES, os.SEEK_END)
            tag = src.read(TAG_BYTES)
        job = self.db.get(Job, job_id)
        path = self._job_dir(job_id) / f"{ORIGINAL_NAME}.enc"
        path.parent.mkdir(parents=True, exist_ok=True)
        os.replace(src_path, path)
        entry = VaultEntry(
            job_id=job_id,
            wrapped_key=wrapped_key,
            expires_at=job.expires_at if job is not None else None,
            encrypted_blob_path=path.relative_to(self.root).as_posix(),
            iv=header[len(MAGIC) :],
            auth_tag=tag,
        )
        if job is not None:
            job.key_id = self.keys.key_id
        self.db.add(entry)
        self.db.flush()
        return entry

    def release_adopted(self, job_id: uuid.UUID, dst_path: Path) -> None:
        """Cofa ``adopt_original`` po wycofaniu transakcji: plik wraca na ``dst_path``.

        Wołać po ``rollback`` (wpis sejfu nie istnieje w bazie). Brak pliku oznacza, że
        przeniesienie się nie odbyło, więc nie ma czego cofać.
        """
        path = self._job_dir(job_id) / f"{ORIGINAL_NAME}.enc"
        if path.is_file():
            dst_path.parent.mkdir(parents=True, exist_ok=True)
            os.replace(path, dst_path)
        self._remove_dir(self._job_dir(job_id))

    def _seal_cipher(self, job_id: uuid.UUID) -> AESGCM:
        # Osobny klucz z klucza zadania, żeby nonce danych w bazie nie dzieliły przestrzeni
        # z nonce porcji plików.
        key = HKDF(
            algorithm=hashes.SHA256(), length=32, salt=None, info=b"velum:intermediate"
        ).derive(self._key(self._entry(job_id)))
        return AESGCM(key)

    def seal(self, job_id: uuid.UUID, context: str, data: bytes) -> bytes:
        """Szyfruje dane pośrednie zadania zapisywane w bazie (np. ścieżki obiektów)."""
        nonce = os.urandom(SEAL_NONCE_BYTES)
        aad = job_id.bytes + context.encode()
        return SEAL_VERSION + nonce + self._seal_cipher(job_id).encrypt(nonce, data, aad)

    def unseal(self, job_id: uuid.UUID, context: str, token: bytes) -> bytes:
        if token[:1] != SEAL_VERSION:
            raise ValueError("Nieobsługiwana wersja szyfrogramu")
        nonce, ciphertext = token[1 : 1 + SEAL_NONCE_BYTES], token[1 + SEAL_NONCE_BYTES :]
        aad = job_id.bytes + context.encode()
        return self._seal_cipher(job_id).decrypt(nonce, ciphertext, aad)

    def _blob_path(self, job_id: uuid.UUID, name: str) -> Path:
        return self._job_dir(job_id) / "blobs" / f"{name}.enc"

    def write_blob(self, job_id: uuid.UUID, name: str, src: BinaryIO) -> None:
        _validate_blob_name(name)
        entry = self._entry(job_id)
        self._write(entry, self._blob_path(job_id, name), aad_for(job_id, f"blob:{name}"), src)

    def read_blob(self, job_id: uuid.UUID, name: str) -> Iterator[bytes]:
        _validate_blob_name(name)
        entry = self._entry(job_id)
        return self._read(entry, self._blob_path(job_id, name), aad_for(job_id, f"blob:{name}"))

    @contextmanager
    def open_blob_writer(self, job_id: uuid.UUID, name: str) -> Iterator[SealedWriter]:
        """Zapis danych pośrednich z ograniczonym przewijaniem (np. podgląd MP4 z PyAV).

        Plik powstaje jako ``.part`` i jest podmieniany atomowo po udanym zapisie; po błędzie
        znika. Jawna treść nie trafia na dysk (rozdz. 7.2).
        """
        _validate_blob_name(name)
        entry = self._entry(job_id)
        path = self._blob_path(job_id, name)
        path.parent.mkdir(parents=True, exist_ok=True)
        part = path.with_name(path.name + ".part")
        writer: SealedWriter | None = None
        try:
            with part.open("w+b") as dst:
                writer = SealedWriter(dst, self._key(entry), aad_for(job_id, f"blob:{name}"))
                yield writer
                writer.close()
                dst.flush()
                os.fsync(dst.fileno())
            os.replace(part, path)
        except BaseException:
            if writer is not None and not writer.closed:
                writer.discard()
            part.unlink(missing_ok=True)
            raise

    def blob_reader(self, job_id: uuid.UUID, name: str) -> DecryptingReader:
        """Dane pośrednie z losowym dostępem (np. odtwarzanie podglądu z ``Range``)."""
        _validate_blob_name(name)
        entry = self._entry(job_id)
        path = self._blob_path(job_id, name)
        if not path.is_file():
            raise VaultNotFoundError("Brak pliku w sejfie")
        return DecryptingReader(self._key(entry), aad_for(job_id, f"blob:{name}"), path.open("rb"))

    def blob_exists(self, job_id: uuid.UUID, name: str) -> bool:
        _validate_blob_name(name)
        return self._blob_path(job_id, name).is_file()

    def blob_size(self, job_id: uuid.UUID, name: str) -> int:
        """Rozmiar jawnej treści (bez odszyfrowania: porcje mają stałą długość)."""
        _validate_blob_name(name)
        return plaintext_size(self._blob_path(job_id, name).stat().st_size)

    def remove_blob(self, job_id: uuid.UUID, name: str) -> None:
        _validate_blob_name(name)
        self._blob_path(job_id, name).unlink(missing_ok=True)

    def shred(self, job_id: uuid.UUID) -> bool:
        """Niszczy klucz zadania (``commit``), potem usuwa pliki. ``False``, gdy sejfu nie było."""
        entry = self.db.get(VaultEntry, job_id)
        if entry is None:
            return False
        self.db.delete(entry)
        self.db.commit()
        self._remove_dir(self._job_dir(job_id))
        return True

    def _remove_dir(self, path: Path) -> bool:
        try:
            shutil.rmtree(path)
        except FileNotFoundError:
            return False
        except OSError:
            # Klucz już nie istnieje, więc pliki są nieczytelne; posprząta je sweep_orphans.
            logger.exception("Nie udało się usunąć katalogu sejfu %s", path.name)
            return False
        return True

    def sweep_orphans(self, min_age_s: float = ORPHAN_MIN_AGE_S) -> int:
        """Usuwa katalogi sejfu bez ``VaultEntry`` i katalogi wysyłek bez ``Upload``.

        Zwraca liczbę usuniętych katalogów.
        """
        from app.models import Upload

        removed = self._sweep_dir(self.root / "vault", VaultEntry.job_id, min_age_s)
        removed += self._sweep_dir(self.root / "uploads", Upload.id, min_age_s)
        return removed

    def _sweep_dir(self, directory: Path, key_column, min_age_s: float) -> int:
        if not directory.is_dir():
            return 0
        candidates: dict[uuid.UUID, Path] = {}
        now = time.time()
        for path in directory.iterdir():
            try:
                item_id = uuid.UUID(path.name)
            except ValueError:
                continue
            if path.is_dir() and now - path.stat().st_mtime >= min_age_s:
                candidates[item_id] = path
        if not candidates:
            return 0
        existing = set(self.db.scalars(select(key_column).where(key_column.in_(list(candidates)))))
        removed = 0
        for item_id, path in candidates.items():
            if item_id not in existing and self._remove_dir(path):
                removed += 1
        return removed


def get_vault(db: Session) -> Vault:
    return Vault(db, get_key_provider(), get_settings().data_dir)
