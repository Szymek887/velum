"""Strumieniowe szyfrowanie plików AES-256-GCM w porcjach po 1 MiB.

Format pliku: ``MAGIC(4) || prefix(7) || porcje``. Każda porcja to szyfrogram z 16-bajtowym
tagiem. Nonce porcji to ``prefix || licznik(4) || znacznik ostatniej porcji(1)``, a AAD to
``aad_base || licznik(4)``. Dzięki temu wykrywane jest uszkodzenie, zmiana kolejności porcji,
obcięcie pliku i dopisanie danych po ostatniej porcji. Pusty plik to jedna pusta porcja
oznaczona jako ostatnia. Cały plik nigdy nie jest trzymany w pamięci.
"""

import io
import math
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
HEADER_BYTES = len(MAGIC) + PREFIX_BYTES
SEALED_CHUNK = CHUNK_SIZE + TAG_BYTES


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


def seal_chunk(
    key: bytes, prefix: bytes, aad_base: bytes, counter: int, last: bool, data: bytes
) -> bytes:
    """Szyfruje jedną porcję pliku sejfu (do zapisu porcjami, np. przy wysyłaniu)."""
    return AESGCM(key).encrypt(_nonce(prefix, counter, last), data, _aad(aad_base, counter))


def plaintext_size(sealed_size: int) -> int:
    """Rozmiar jawnej treści pliku sejfu o rozmiarze ``sealed_size`` (z nagłówkiem)."""
    body = sealed_size - HEADER_BYTES
    if body < TAG_BYTES:
        raise VaultFormatError("Nieprawidłowy rozmiar pliku sejfu")
    full, rest = divmod(body, SEALED_CHUNK)
    if rest == 0:
        return full * CHUNK_SIZE
    if rest < TAG_BYTES:
        raise VaultFormatError("Plik sejfu jest obcięty")
    return full * CHUNK_SIZE + rest - TAG_BYTES


def encrypt_stream(
    key: bytes, aad_base: bytes, src: BinaryIO, dst: BinaryIO
) -> tuple[bytes, bytes]:
    """Szyfruje ``src`` do ``dst``. Zwraca losowy prefiks nonce i tag ostatniej porcji."""
    prefix = os.urandom(PREFIX_BYTES)
    dst.write(MAGIC + prefix)
    counter = 0
    chunk = _read_exact(src, CHUNK_SIZE)
    while True:
        following = _read_exact(src, CHUNK_SIZE) if len(chunk) == CHUNK_SIZE else b""
        last = not following
        sealed = seal_chunk(key, prefix, aad_base, counter, last, chunk)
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


def _open_sealed(
    cipher: AESGCM, prefix: bytes, aad_base: bytes, counter: int, last: bool, sealed: bytes
) -> bytes:
    aad = _aad(aad_base, counter)
    try:
        return cipher.decrypt(_nonce(prefix, counter, last), sealed, aad)
    except InvalidTag:
        # Porcja poprawna z przeciwnym znacznikiem: plik obcięty albo z dopisanymi danymi.
        try:
            cipher.decrypt(_nonce(prefix, counter, not last), sealed, aad)
        except InvalidTag:
            raise InvalidTag() from None
        if last:
            raise VaultFormatError("Plik sejfu jest obcięty") from None
        raise VaultFormatError("Dane po ostatniej porcji pliku sejfu") from None


class DecryptingReader(io.RawIOBase):
    """Odczyt pliku sejfu z losowym dostępem; w pamięci najwyżej jedna jawna porcja.

    Pozwala bibliotekom mediów (PyAV) czytać i przewijać oryginał bez zapisu jawnej
    treści na dysk.
    """

    def __init__(self, key: bytes, aad_base: bytes, src: BinaryIO) -> None:
        super().__init__()
        self._cipher = AESGCM(key)
        self._aad_base = aad_base
        self._src = src
        header = _read_exact(src, HEADER_BYTES)
        if len(header) != HEADER_BYTES or not header.startswith(MAGIC):
            raise VaultFormatError("Nieprawidłowy nagłówek pliku sejfu")
        self._prefix = header[len(MAGIC) :]
        sealed_size = src.seek(0, io.SEEK_END)
        self._size = plaintext_size(sealed_size)
        self._chunks = max(1, math.ceil((sealed_size - HEADER_BYTES) / SEALED_CHUNK))
        self._pos = 0
        self._cached: tuple[int, bytes] | None = None

    def readable(self) -> bool:
        return True

    def seekable(self) -> bool:
        return True

    def tell(self) -> int:
        return self._pos

    def seek(self, offset: int, whence: int = io.SEEK_SET) -> int:
        base = {io.SEEK_SET: 0, io.SEEK_CUR: self._pos, io.SEEK_END: self._size}[whence]
        position = base + offset
        if position < 0:
            raise ValueError("Ujemna pozycja w pliku")
        self._pos = position
        return position

    def _chunk(self, index: int) -> bytes:
        if self._cached is not None and self._cached[0] == index:
            return self._cached[1]
        self._src.seek(HEADER_BYTES + index * SEALED_CHUNK)
        sealed = _read_exact(self._src, SEALED_CHUNK)
        last = index == self._chunks - 1
        plain = _open_sealed(self._cipher, self._prefix, self._aad_base, index, last, sealed)
        self._cached = (index, plain)
        return plain

    def readinto(self, buffer) -> int:
        """Wypełnia bufor w całości (także przez granice porcji), krócej tylko na końcu."""
        view = memoryview(buffer).cast("B")
        done = 0
        while done < len(view) and self._pos < self._size:
            index, offset = divmod(self._pos, CHUNK_SIZE)
            chunk = self._chunk(index)
            count = min(len(view) - done, len(chunk) - offset)
            view[done : done + count] = chunk[offset : offset + count]
            done += count
            self._pos += count
        return done

    def close(self) -> None:
        if not self.closed:
            self._src.close()
        super().close()


class SealedWriter(io.RawIOBase):
    """Zapis pliku sejfu z ograniczonym przewijaniem, np. dla muxera MP4 z PyAV.

    Muxer pisze sekwencyjnie, a na końcu wraca do nagłówka atomu ``mdat``, żeby wpisać jego
    rozmiar. Dlatego pierwsza porcja zostaje w pamięci do ``close``, a każda kolejna jest
    szyfrowana, gdy tylko zacznie się następna. Zapis jest dozwolony w pierwszej porcji
    i w bieżącej (jeszcze niezaszyfrowanej); powrót dalej to ``VaultFormatError``. Jawna
    treść nigdy nie trafia na dysk. ``dst`` musi pozwalać na ``seek`` (miejsce pierwszej
    porcji jest rezerwowane i wypełniane przy zamknięciu).
    """

    def __init__(self, dst: BinaryIO, key: bytes, aad_base: bytes) -> None:
        super().__init__()
        self._dst = dst
        self._key = key
        self._aad_base = aad_base
        self._prefix = os.urandom(PREFIX_BYTES)
        dst.write(MAGIC + self._prefix)
        self._first = bytearray()
        # Bieżąca porcja o numerze ``_index`` (od 1); porcje 1..``_index`` − 1 są zapisane.
        self._current = bytearray()
        self._index = 0
        self._size = 0
        self._pos = 0

    def writable(self) -> bool:
        return True

    def seekable(self) -> bool:
        return True

    def tell(self) -> int:
        return self._pos

    def seek(self, offset: int, whence: int = io.SEEK_SET) -> int:
        base = {io.SEEK_SET: 0, io.SEEK_CUR: self._pos, io.SEEK_END: self._size}[whence]
        position = base + offset
        if not 0 <= position <= self._size:
            raise ValueError("Pozycja poza zapisaną częścią pliku")
        self._pos = position
        return position

    def _seal(self, counter: int, last: bool, data: bytes | bytearray) -> bytes:
        return seal_chunk(self._key, self._prefix, self._aad_base, counter, last, bytes(data))

    def _flush_current(self) -> None:
        """Szyfruje pełną bieżącą porcję (nie ostatnią) i zaczyna następną."""
        self._dst.seek(HEADER_BYTES + self._index * SEALED_CHUNK)
        self._dst.write(self._seal(self._index, False, self._current))
        self._index += 1
        self._current = bytearray()

    def _overwrite(self, data: bytes) -> None:
        start = self._pos
        if start + len(data) <= len(self._first):
            self._first[start : start + len(data)] = data
            return
        current_start = self._index * CHUNK_SIZE if self._index else CHUNK_SIZE
        if self._index and start >= current_start:
            offset = start - current_start
            self._current[offset : offset + len(data)] = data
            return
        raise VaultFormatError("Zapis w już zaszyfrowanej części pliku")

    def _append(self, data: memoryview) -> None:
        while data:
            if self._index == 0:
                room = CHUNK_SIZE - len(self._first)
                if room:
                    self._first += data[:room]
                    data = data[room:]
                    continue
                self._index = 1
            elif len(self._current) == CHUNK_SIZE:
                self._flush_current()
            room = CHUNK_SIZE - len(self._current)
            self._current += data[:room]
            data = data[room:]

    def write(self, data) -> int:  # type: ignore[override]
        view = memoryview(data).cast("B")
        length = len(view)
        overlap = min(length, max(0, self._size - self._pos))
        if overlap:
            self._overwrite(bytes(view[:overlap]))
        if overlap < length:
            self._append(view[overlap:])
        self._pos += length
        self._size = max(self._size, self._pos)
        return length

    def close(self) -> None:
        if self.closed:
            return
        if self._index == 0:
            self._dst.seek(HEADER_BYTES)
            self._dst.write(self._seal(0, True, self._first))
        else:
            self._dst.seek(HEADER_BYTES + self._index * SEALED_CHUNK)
            self._dst.write(self._seal(self._index, True, self._current))
            self._dst.seek(HEADER_BYTES)
            self._dst.write(self._seal(0, False, self._first))
        self._dst.flush()
        self._first = self._current = bytearray()
        super().close()

    def discard(self) -> None:
        """Zamyka bez zapisu reszty (po błędzie muxera); plik docelowy trzeba usunąć."""
        self._first = self._current = bytearray()
        super().close()
