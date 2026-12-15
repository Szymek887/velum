"""Zapis pliku sejfu z poprawką nagłówka (muxer MP4) bez jawnej treści na dysku."""

import io
import os

import pytest

from app.crypto.keys import KeyProvider
from app.models import JobStatus, Role
from app.vault.service import Vault
from app.vault.stream import CHUNK_SIZE, DecryptingReader, SealedWriter, VaultFormatError
from tests.factories import make_job, make_user

KEY = bytes(range(32))
AAD = b"aad"


def _write(parts: list[tuple[int | None, bytes]]) -> bytes:
    """Zapisuje porcje (``None`` = dopisanie na końcu, liczba = zapis od tej pozycji)."""
    raw = io.BytesIO()
    writer = SealedWriter(raw, KEY, AAD)
    for position, data in parts:
        writer.seek(
            position if position is not None else 0,
            io.SEEK_SET if position is not None else io.SEEK_END,
        )
        writer.write(data)
    writer.close()
    return raw.getvalue()


def _read(sealed: bytes) -> bytes:
    return DecryptingReader(KEY, AAD, io.BytesIO(sealed)).read()


def test_sealed_writer_roundtrip_with_header_patch():
    body = os.urandom(3 * CHUNK_SIZE + 1234)
    sealed = _write([(None, b"\0" * 8), (None, body), (0, b"ROZMIAR!")])

    assert _read(sealed) == b"ROZMIAR!" + body
    assert b"ROZMIAR" not in sealed


def test_sealed_writer_small_file_single_chunk():
    sealed = _write([(None, b"maly plik"), (2, b"L")])

    assert _read(sealed) == b"maLy plik"


def test_sealed_writer_exact_chunk_multiple():
    body = os.urandom(2 * CHUNK_SIZE)

    assert _read(_write([(None, body)])) == body


def test_sealed_writer_empty_file():
    assert _read(_write([])) == b""


def test_sealed_writer_allows_patch_in_current_chunk():
    body = os.urandom(CHUNK_SIZE + 100)
    sealed = _write([(None, body), (CHUNK_SIZE + 10, b"XY")])

    expected = bytearray(body)
    expected[CHUNK_SIZE + 10 : CHUNK_SIZE + 12] = b"XY"
    assert _read(sealed) == bytes(expected)


def test_sealed_writer_rejects_seek_into_sealed_chunk():
    raw = io.BytesIO()
    writer = SealedWriter(raw, KEY, AAD)
    writer.write(os.urandom(3 * CHUNK_SIZE))

    writer.seek(CHUNK_SIZE + 5)
    with pytest.raises(VaultFormatError):
        writer.write(b"x")


def test_sealed_writer_reports_position():
    raw = io.BytesIO()
    writer = SealedWriter(raw, KEY, AAD)
    writer.write(b"abc")

    assert writer.tell() == 3
    assert writer.seek(0, io.SEEK_END) == 3
    assert writer.seekable() and writer.writable()


@pytest.fixture
def vault(db, tmp_path) -> Vault:
    return Vault(db, KeyProvider(KEY), tmp_path)


@pytest.fixture
def job(db, vault):
    owner = make_user(db, login="operator", role=Role.OPERATOR)
    job = make_job(db, owner=owner, status=JobStatus.DO_PRZEGLADU)
    vault.create(job)
    db.commit()
    return job


def test_blob_writer_and_reader_roundtrip(vault, job):
    data = os.urandom(CHUNK_SIZE + 77)
    with vault.open_blob_writer(job.id, "preview-original") as out:
        out.write(b"\0" * 4)
        out.write(data)
        out.seek(0)
        out.write(b"MOOV")

    reader = vault.blob_reader(job.id, "preview-original")
    assert reader.read() == b"MOOV" + data
    reader.seek(CHUNK_SIZE)
    assert reader.read(10) == (b"MOOV" + data)[CHUNK_SIZE : CHUNK_SIZE + 10]
    assert vault.blob_size(job.id, "preview-original") == CHUNK_SIZE + 81


def test_blob_writer_failure_leaves_nothing(vault, job, tmp_path):
    with pytest.raises(RuntimeError), vault.open_blob_writer(job.id, "preview-result-1") as out:
        out.write(b"dane")
        raise RuntimeError("muxer")

    assert not vault.blob_exists(job.id, "preview-result-1")
    assert not list(tmp_path.rglob("*.part"))


def test_blob_remove(vault, job):
    with vault.open_blob_writer(job.id, "preview-result-1") as out:
        out.write(b"x")

    vault.remove_blob(job.id, "preview-result-1")

    assert not vault.blob_exists(job.id, "preview-result-1")
