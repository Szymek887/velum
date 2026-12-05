"""Strumieniowe szyfrowanie plików AES-256-GCM w porcjach po 1 MiB.

Format pliku: ``MAGIC(4) || prefix(7) || porcje``. Każda porcja to szyfrogram z 16-bajtowym
tagiem. Nonce porcji to ``prefix || licznik(4) || znacznik ostatniej porcji(1)``, a AAD to
``aad_base || licznik(4)``. Dzięki temu wykrywane jest uszkodzenie, zmiana kolejności porcji,
obcięcie pliku i dopisanie danych po ostatniej porcji. Pusty plik to jedna pusta porcja
oznaczona jako ostatnia. Cały plik nigdy nie jest trzymany w pamięci.
"""

import os
import uuid
from collections.abc import Iterator
from typing import BinaryIO

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

CHUNK_SIZE = 1024 * 1024
MAGIC = b"VLM1"
PREFIX_BYTES = 7
TAG_BYTES = 16
MAX_CHUNKS = 2**32


class VaultFormatError(ValueError):
    """Plik sejfu ma nieprawidłową strukturę (nagłówek, obcięcie, dane po końcu)."""


def aad_for(job_id: uuid.UUID, name: str) -> bytes:
    return job_id.bytes + name.encode()


def _nonce(prefix: bytes, counter: int, last: bool) -> bytes:
    if counter >= MAX_CHUNKS:
        raise VaultFormatError("Plik jest zbyt duży")
    return prefix + counter.to_bytes(4, "big") + (b"\x01" if last else b"\x00")


def _aad(aad_base: bytes, counter: int) -> bytes:
    return aad_base + counter.to_bytes(4, "big")


def _read_exact(src: BinaryIO, size: int) -> bytes:
    """Czyta ``size`` bajtów albo mniej tylko na końcu strumienia."""
    parts: list[bytes] = []
    remaining = size
    while remaining:
        part = src.read(remaining)
        if not part:
            break
        parts.append(part)
        remaining -= len(part)
    return b"".join(parts)


def encrypt_stream(
    key: bytes, aad_base: bytes, src: BinaryIO, dst: BinaryIO
) -> tuple[bytes, bytes]:
    """Szyfruje ``src`` do ``dst``. Zwraca losowy prefiks nonce i tag ostatniej porcji."""
    cipher = AESGCM(key)
    prefix = os.urandom(PREFIX_BYTES)
    dst.write(MAGIC + prefix)
    counter = 0
    chunk = _read_exact(src, CHUNK_SIZE)
    while True:
        following = _read_exact(src, CHUNK_SIZE) if len(chunk) == CHUNK_SIZE else b""
        last = not following
        sealed = cipher.encrypt(_nonce(prefix, counter, last), chunk, _aad(aad_base, counter))
        dst.write(sealed)
        if last:
            return prefix, sealed[-TAG_BYTES:]
        chunk = following
        counter += 1


def decrypt_stream(key: bytes, aad_base: bytes, src: BinaryIO) -> Iterator[bytes]:
    """Zwraca kolejne porcje jawnego tekstu; przy naruszeniu integralności rzuca wyjątek."""
    cipher = AESGCM(key)
    header = _read_exact(src, len(MAGIC) + PREFIX_BYTES)
    if len(header) != len(MAGIC) + PREFIX_BYTES or not header.startswith(MAGIC):
        raise VaultFormatError("Nieprawidłowy nagłówek pliku sejfu")
    prefix = header[len(MAGIC) :]
    sealed_size = CHUNK_SIZE + TAG_BYTES
    counter = 0
    sealed = _read_exact(src, sealed_size)
    while True:
        following = _read_exact(src, sealed_size) if len(sealed) == sealed_size else b""
        expected_last = not following
        aad = _aad(aad_base, counter)
        try:
            chunk = cipher.decrypt(_nonce(prefix, counter, expected_last), sealed, aad)
        except InvalidTag:
            # Porcja może być poprawna z przeciwnym znacznikiem: wtedy plik jest obcięty
            # (brak ostatniej porcji) albo ma dopisane dane po ostatniej porcji.
            try:
                cipher.decrypt(_nonce(prefix, counter, not expected_last), sealed, aad)
            except InvalidTag:
                raise InvalidTag() from None
            if expected_last:
                raise VaultFormatError("Plik sejfu jest obcięty") from None
            raise VaultFormatError("Dane po ostatniej porcji pliku sejfu") from None
        yield chunk
        if expected_last:
            return
        sealed = following
        counter += 1
