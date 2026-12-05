"""Klucz główny, wyprowadzanie kluczy HKDF i opakowywanie kluczy zadań (WF-34, NF-10)."""

import base64
import os
import uuid
from functools import lru_cache
from pathlib import Path

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from app.config import get_settings

MASTER_KEY_ID = "master-v1"
KEY_BYTES = 32
NONCE_BYTES = 12


class KeyProvider:
    """Wyprowadza klucze do konkretnych celów z klucza głównego, którego nie ujawnia."""

    def __init__(self, master_key: bytes, key_id: str = MASTER_KEY_ID) -> None:
        if len(master_key) != KEY_BYTES:
            raise ValueError("Klucz główny musi mieć 32 bajty")
        self._master_key = master_key
        self.key_id = key_id

    def derive(self, purpose: str) -> bytes:
        hkdf = HKDF(
            algorithm=hashes.SHA256(),
            length=KEY_BYTES,
            salt=None,
            info=f"velum:{self.key_id}:{purpose}".encode(),
        )
        return hkdf.derive(self._master_key)

    def wrap(self, data_key: bytes, job_id: uuid.UUID) -> bytes:
        nonce = os.urandom(NONCE_BYTES)
        return nonce + AESGCM(self.derive("vault-kek")).encrypt(nonce, data_key, job_id.bytes)

    def unwrap(self, wrapped: bytes, job_id: uuid.UUID) -> bytes:
        nonce, ciphertext = wrapped[:NONCE_BYTES], wrapped[NONCE_BYTES:]
        return AESGCM(self.derive("vault-kek")).decrypt(nonce, ciphertext, job_id.bytes)


def load_master_key(path: Path) -> bytes:
    try:
        encoded = path.read_text()
    except FileNotFoundError:
        raise RuntimeError(f"Brak pliku klucza głównego: {path}") from None
    return base64.b64decode("".join(encoded.split()), validate=True)


@lru_cache
def get_key_provider() -> KeyProvider:
    return KeyProvider(load_master_key(get_settings().master_key_file))
