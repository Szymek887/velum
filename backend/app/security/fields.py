"""Szyfrowanie pojedynczych pól bazy (np. sekretów TOTP) AES-256-GCM (NF-10)."""

import base64
import os

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.config import get_settings

NONCE_BYTES = 12


def _key() -> bytes:
    key = base64.b64decode(get_settings().secret_key)
    if len(key) != 32:
        raise ValueError("VELUM_SECRET_KEY musi zawierać 32 bajtów zakodowanych w base64")
    return key


def encrypt(plaintext: str) -> bytes:
    nonce = os.urandom(NONCE_BYTES)
    return nonce + AESGCM(_key()).encrypt(nonce, plaintext.encode(), None)


def decrypt(token: bytes) -> str:
    nonce, ciphertext = token[:NONCE_BYTES], token[NONCE_BYTES:]
    return AESGCM(_key()).decrypt(nonce, ciphertext, None).decode()
