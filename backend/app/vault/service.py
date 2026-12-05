"""Usługa sejfu: zaszyfrowany oryginał i dane pośrednie zadania (WF-34, NF-10, NF-14).

Każde zadanie ma własny losowy klucz, przechowywany w ``VaultEntry`` tylko w postaci
opakowanej kluczem wyprowadzonym z klucza głównego. Pliki leżą w ``root/vault/<job_id>/``.
"""

import os
import re
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import BinaryIO

from sqlalchemy.orm import Session

from app.config import get_settings
from app.crypto.keys import KeyProvider, get_key_provider
from app.models import Job, VaultEntry
from app.vault.stream import aad_for, decrypt_stream, encrypt_stream

ORIGINAL_NAME = "original"
BLOB_NAME = re.compile(r"[a-z0-9_-]{1,64}")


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


def get_vault(db: Session) -> Vault:
    return Vault(db, get_key_provider(), get_settings().data_dir)
