"""Szyfrowanie pojedynczych pól bazy (np. sekretów TOTP) AES-256-GCM (NF-10).

Format: bajt wersji, 12-bajtowy nonce, szyfrogram z tagiem. Kontekst (kolumna i wiersz)
jest danymi uwierzytelnianymi, więc szyfrogramu nie da się przenieść do innego wiersza.
"""

import os

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.crypto.keys import get_key_provider

VERSION = b"\x01"
NONCE_BYTES = 12


def _cipher() -> AESGCM:
    return AESGCM(get_key_provider().derive("fields"))


def encrypt(plaintext: str, context: str) -> bytes:
    nonce = os.urandom(NONCE_BYTES)
    return VERSION + nonce + _cipher().encrypt(nonce, plaintext.encode(), context.encode())


def decrypt(token: bytes, context: str) -> str:
    if token[:1] != VERSION:
        raise ValueError("Nieobsługiwana wersja szyfrogramu")
    nonce, ciphertext = token[1 : 1 + NONCE_BYTES], token[1 + NONCE_BYTES :]
    return _cipher().decrypt(nonce, ciphertext, context.encode()).decode()


def totp_context(user_id: int) -> str:
    return f"users.totp_secret:{user_id}"
