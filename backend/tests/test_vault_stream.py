import io
import os
import uuid

import pytest
from cryptography.exceptions import InvalidTag

from app.vault.stream import (
    CHUNK_SIZE,
    MAGIC,
    VaultFormatError,
    aad_for,
    decrypt_stream,
    encrypt_stream,
)

KEY = bytes(range(32))
AAD = aad_for(uuid.UUID(int=1), "original")
HEADER = len(MAGIC) + 7
SEALED_CHUNK = CHUNK_SIZE + 16


def _encrypt(data: bytes, aad: bytes = AAD) -> bytes:
    dst = io.BytesIO()
    encrypt_stream(KEY, aad, io.BytesIO(data), dst)
    return dst.getvalue()


def _decrypt(blob: bytes, aad: bytes = AAD) -> bytes:
    return b"".join(decrypt_stream(KEY, aad, io.BytesIO(blob)))


@pytest.mark.parametrize(
    "size", [0, 1, CHUNK_SIZE - 1, CHUNK_SIZE, CHUNK_SIZE + 1, 3 * CHUNK_SIZE + 5]
)
def test_roundtrip_sizes(size):
    data = os.urandom(size)

    assert _decrypt(_encrypt(data)) == data


def test_encrypt_returns_prefix_and_last_tag():
    dst = io.BytesIO()

    prefix, tag = encrypt_stream(KEY, AAD, io.BytesIO(b"dane"), dst)

    blob = dst.getvalue()
    assert blob.startswith(MAGIC + prefix)
    assert len(prefix) == 7
    assert blob.endswith(tag)
    assert len(tag) == 16


def test_ciphertext_does_not_contain_plaintext():
    data = b"Jan Kowalski, PESEL 44051401359. " * 1000

    blob = _encrypt(data)

    assert b"Jan Kowalski" not in blob
    assert blob.startswith(MAGIC)


def test_truncated_file_is_rejected():
    blob = _encrypt(os.urandom(3 * CHUNK_SIZE + 5))

    with pytest.raises((VaultFormatError, InvalidTag)):
        _decrypt(blob[:-3])
    with pytest.raises(VaultFormatError):
        _decrypt(blob[: HEADER + 3 * SEALED_CHUNK])


def test_data_after_last_chunk_is_rejected():
    blob = _encrypt(b"dane")
    appended = blob + _encrypt(b"wiecej")[HEADER:]

    with pytest.raises((VaultFormatError, InvalidTag)):
        _decrypt(appended)


def test_full_last_chunk_followed_by_data_is_rejected():
    blob = _encrypt(os.urandom(CHUNK_SIZE))

    with pytest.raises(VaultFormatError, match="po ostatniej porcji"):
        _decrypt(blob + b"x" * 32)


def test_reordered_chunks_are_rejected():
    blob = _encrypt(os.urandom(3 * CHUNK_SIZE + 5))
    first = blob[HEADER : HEADER + SEALED_CHUNK]
    second = blob[HEADER + SEALED_CHUNK : HEADER + 2 * SEALED_CHUNK]
    reordered = blob[:HEADER] + second + first + blob[HEADER + 2 * SEALED_CHUNK :]

    with pytest.raises(InvalidTag):
        _decrypt(reordered)


def test_wrong_aad_is_rejected():
    blob = _encrypt(b"dane")

    with pytest.raises(InvalidTag):
        _decrypt(blob, aad_for(uuid.UUID(int=2), "original"))
    with pytest.raises(InvalidTag):
        _decrypt(blob, aad_for(uuid.UUID(int=1), "audio"))


def test_bad_magic_is_rejected():
    blob = _encrypt(b"dane")

    with pytest.raises(VaultFormatError):
        _decrypt(b"XXXX" + blob[len(MAGIC) :])
    with pytest.raises(VaultFormatError):
        _decrypt(blob[:5])


def test_same_data_twice_gives_different_ciphertext():
    assert _encrypt(b"dane") != _encrypt(b"dane")


def test_vault_format_error_is_value_error():
    assert issubclass(VaultFormatError, ValueError)


def test_reader_random_access():
    from app.vault.stream import DecryptingReader

    data = os.urandom(3 * CHUNK_SIZE + CHUNK_SIZE // 2)
    reader = DecryptingReader(KEY, AAD, io.BytesIO(_encrypt(data)))

    reader.seek(1_048_570)
    assert reader.read(20) == data[1_048_570:1_048_590]
    assert reader.seek(0, io.SEEK_END) == len(data)
    reader.seek(-10, io.SEEK_END)
    assert reader.read() == data[-10:]
    reader.seek(0)
    assert reader.read() == data


def test_reader_of_empty_file():
    from app.vault.stream import DecryptingReader

    reader = DecryptingReader(KEY, AAD, io.BytesIO(_encrypt(b"")))
    assert reader.read() == b""
    assert reader.seek(0, io.SEEK_END) == 0


def test_reader_detects_truncation_at_chunk_boundary():
    from app.vault.stream import DecryptingReader

    blob = _encrypt(os.urandom(3 * CHUNK_SIZE + 5))
    reader = DecryptingReader(KEY, AAD, io.BytesIO(blob[: HEADER + 2 * SEALED_CHUNK]))

    assert len(reader.read(CHUNK_SIZE)) == CHUNK_SIZE
    with pytest.raises(VaultFormatError):
        reader.read()


def test_reader_rejects_wrong_key():
    from app.vault.stream import DecryptingReader

    reader = DecryptingReader(bytes(32), AAD, io.BytesIO(_encrypt(b"abc")))
    with pytest.raises(InvalidTag):
        reader.read()


def test_plaintext_size_matches_sealed_layout():
    from app.vault.stream import plaintext_size

    for size in (0, 1, CHUNK_SIZE, CHUNK_SIZE + 1, 3 * CHUNK_SIZE + 5):
        assert plaintext_size(len(_encrypt(os.urandom(size)))) == size


def test_seal_chunk_matches_stream_format():
    from app.vault.stream import seal_chunk

    data = os.urandom(CHUNK_SIZE + 10)
    blob = _encrypt(data)
    prefix = blob[len(MAGIC) : HEADER]
    rebuilt = (
        blob[:HEADER]
        + seal_chunk(KEY, prefix, AAD, 0, False, data[:CHUNK_SIZE])
        + seal_chunk(KEY, prefix, AAD, 1, True, data[CHUNK_SIZE:])
    )
    assert _decrypt(rebuilt) == data
