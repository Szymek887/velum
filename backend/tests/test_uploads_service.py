import io
import os
import random
import threading
import uuid
from datetime import timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.crypto.keys import KeyProvider
from app.models import AuditLog, Job, JobType, Role, Upload
from app.uploads import UploadError, UploadStore
from app.vault.service import Vault
from app.vault.stream import CHUNK_SIZE, HEADER_BYTES
from tests.factories import make_user
from velum_engine.contract import Container
from velum_engine.testing import make_media

KEYS = KeyProvider(bytes(range(32)))
MiB = CHUNK_SIZE


@pytest.fixture
def owner(db):
    return make_user(db, login="operator", role=Role.OPERATOR)


@pytest.fixture
def uploads(db, tmp_path) -> UploadStore:
    return UploadStore(db, KEYS, tmp_path)


def _media(**kwargs) -> bytes:
    buf = io.BytesIO()
    make_media(buf, **kwargs)
    return buf.getvalue()


def _send(uploads, owner, data: bytes, name: str = "wywiad.mp4", chunk: int = MiB) -> Upload:
    upload = uploads.create(owner, name, len(data))
    for offset in range(0, len(data), chunk):
        uploads.append(upload.id, owner, offset, data[offset : offset + chunk])
    return upload


def _upload_dir(tmp_path, upload):
    return tmp_path / "uploads" / str(upload.id)


def _error(call) -> UploadError:
    with pytest.raises(UploadError) as excinfo:
        call()
    return excinfo.value


def test_chunked_upload_is_encrypted_on_arrival(uploads, owner, tmp_path):
    data = os.urandom(2 * MiB + 100)
    upload = uploads.create(owner, "wywiad.mp4", len(data))
    uploads.append(upload.id, owner, 0, data[: 2 * MiB])

    files = list(_upload_dir(tmp_path, upload).iterdir())
    assert [f.name for f in files] == ["original.enc.part"]
    stored = files[0].read_bytes()
    assert data[1000:1064] not in stored
    assert upload.received_bytes == 2 * MiB


def test_resume_after_interrupted_write(uploads, owner, tmp_path):
    big = os.urandom(MiB + 300_000)
    upload = uploads.create(owner, "wywiad.mp4", len(big))
    uploads.append(upload.id, owner, 0, big[:MiB])
    part = _upload_dir(tmp_path, upload) / "original.enc.part"
    with part.open("ab") as f:
        f.write(b"przerwany zapis porcji")

    uploads.append(upload.id, owner, MiB, big[MiB:])

    assert part.stat().st_size == HEADER_BYTES + (MiB + 16) + (len(big) - MiB + 16)
    reader = uploads.reader(upload)
    assert reader.read() == big


def test_wrong_offset_conflict(uploads, owner):
    upload = uploads.create(owner, "wywiad.mp4", 3 * MiB)
    uploads.append(upload.id, owner, 0, os.urandom(MiB))

    error = _error(lambda: uploads.append(upload.id, owner, 0, os.urandom(MiB)))
    assert error.status == 409
    assert str(MiB) in error.message


def test_unaligned_chunk_rejected(uploads, owner):
    upload = uploads.create(owner, "wywiad.mp4", 3 * MiB)
    error = _error(lambda: uploads.append(upload.id, owner, 0, os.urandom(MiB + 1)))
    assert error.status == 422


def test_chunk_beyond_size_rejected(uploads, owner):
    upload = uploads.create(owner, "wywiad.mp4", 10)
    error = _error(lambda: uploads.append(upload.id, owner, 0, os.urandom(11)))
    assert error.status == 422


def test_extension_rejected_before_upload(uploads, owner):
    error = _error(lambda: uploads.create(owner, "nagranie.avi", 100))
    assert error.status == 422
    assert "MP4, MOV, MP3" in error.message


def test_filename_stripped_of_directories(uploads, owner):
    assert uploads.create(owner, "C:\\Users\\jan\\wywiad.MP4", 10).filename == "wywiad.MP4"
    assert uploads.create(owner, "../../etc/wywiad.mov", 10).filename == "wywiad.mov"


def test_too_large_rejected(uploads, owner):
    error = _error(lambda: uploads.create(owner, "wywiad.mp4", 33 * 1024**3))
    assert error.status == 413


def test_too_many_open_uploads(uploads, owner):
    for _ in range(20):
        uploads.create(owner, "wywiad.mp4", 10)
    assert _error(lambda: uploads.create(owner, "wywiad.mp4", 10)).status == 429


def test_checked_but_unused_uploads_count_towards_limit(uploads, owner):
    # Sprawdzone wysyłki bez zadania też zajmują dysk, więc nie można ich gromadzić bez końca.
    for _ in range(20):
        uploads.complete(_send(uploads, owner, _media()).id, owner, ip=None)
    assert _error(lambda: uploads.create(owner, "wywiad.mp4", 10)).status == 429


def test_complete_valid_mp4_stores_media(uploads, owner):
    upload = _send(uploads, owner, _media())

    info = uploads.complete(upload.id, owner, ip=None)

    assert info.container == Container.MP4
    assert upload.media == info.to_json()


def test_complete_requires_whole_file(uploads, owner):
    upload = uploads.create(owner, "wywiad.mp4", 2 * MiB)
    uploads.append(upload.id, owner, 0, os.urandom(MiB))
    assert _error(lambda: uploads.complete(upload.id, owner, ip=None)).status == 409


def test_complete_avi_rejects_and_shreds(uploads, owner, db, tmp_path):
    upload = _send(uploads, owner, _media(fmt="avi", video="mpeg4", audio=None), "x.mp4")

    error = _error(lambda: uploads.complete(upload.id, owner, ip="10.0.0.1"))

    assert error.status == 422
    assert "MP4, MOV, MP3" in error.message
    assert db.get(Upload, upload.id) is None
    assert not _upload_dir(tmp_path, upload).exists()
    entry = db.scalars(select(AuditLog).where(AuditLog.action == "upload.rejected")).one()
    assert entry.details == {"code": "format"}
    assert entry.user_id == owner.id


def test_complete_garbage_returns_422(uploads, owner):
    upload = _send(uploads, owner, random.Random(7).randbytes(300_000))
    error = _error(lambda: uploads.complete(upload.id, owner, ip=None))
    assert error.status == 422
    assert "uszkodzony" in error.message


def test_other_user_cannot_touch_upload(uploads, owner, db):
    other = make_user(db, login="inny", role=Role.OPERATOR)
    upload = uploads.create(owner, "wywiad.mp4", 10)
    assert _error(lambda: uploads.get(upload.id, other)).status == 404
    assert _error(lambda: uploads.append(upload.id, other, 0, b"x" * 10)).status == 404


def test_stale_upload_removed_after_24h(uploads, owner, db, tmp_path, frozen_clock):
    upload = uploads.create(owner, "wywiad.mp4", 2 * MiB)
    uploads.append(upload.id, owner, 0, os.urandom(MiB))

    frozen_clock.advance(timedelta(hours=23))
    assert uploads.sweep_stale(frozen_clock.now) == 0
    frozen_clock.advance(timedelta(hours=1, seconds=1))
    assert uploads.sweep_stale(frozen_clock.now) == 1

    assert db.get(Upload, upload.id) is None
    assert not _upload_dir(tmp_path, upload).exists()
    entry = db.scalars(select(AuditLog).where(AuditLog.action == "upload.deleted")).one()
    assert (entry.object_id, entry.user_id) == (str(upload.id), None)
    assert entry.details == {"reason": "expired"}


def test_promote_moves_file_into_vault(uploads, owner, db, tmp_path):
    data = _media()
    upload = _send(uploads, owner, data)
    uploads.complete(upload.id, owner, ip=None)
    job = Job(id=upload.id, owner_id=owner.id, type=JobType.PLIK, retention_s=60, source="a.mp4")
    db.add(job)
    db.flush()
    vault = Vault(db, KEYS, tmp_path)

    uploads.promote(upload, vault)
    db.commit()
    uploads.finish_promote(upload.id)

    assert db.get(Upload, upload.id) is None
    assert not _upload_dir(tmp_path, upload).exists()
    with vault.original_reader(job.id) as reader:
        assert reader.read() == data


def test_undo_promote_returns_file_to_upload(uploads, owner, db, tmp_path):
    data = _media()
    upload = _send(uploads, owner, data)
    uploads.complete(upload.id, owner, ip=None)
    upload_id = upload.id
    db.add(Job(id=upload_id, owner_id=owner.id, type=JobType.PLIK, retention_s=60, source="a.mp4"))
    db.flush()
    vault = Vault(db, KEYS, tmp_path)
    uploads.promote(upload, vault)

    # Commit się nie udał: transakcja wycofana, plik wraca do wysyłki.
    db.rollback()
    uploads.undo_promote(upload_id, vault)

    upload = db.get(Upload, upload_id)
    assert upload is not None and upload.media is not None
    assert not (tmp_path / "vault" / str(upload_id)).exists()
    with uploads.reader(upload) as reader:
        assert reader.read() == data


def test_concurrent_append_same_offset(_engine, owner, tmp_path):
    with Session(_engine, expire_on_commit=False) as first, Session(_engine) as second:
        store_a = UploadStore(first, KEYS, tmp_path)
        store_b = UploadStore(second, KEYS, tmp_path)
        upload = store_a.create(owner, "wywiad.mp4", 2 * MiB)
        # Pierwsza sesja trzyma blokadę wiersza, jakby właśnie zapisywała porcję.
        first.scalars(select(Upload).where(Upload.id == upload.id).with_for_update()).one()
        results: list[object] = []

        def other_tab():
            try:
                store_b.append(upload.id, owner, 0, os.urandom(MiB))
                results.append("ok")
            except UploadError as error:
                results.append(error.status)

        thread = threading.Thread(target=other_tab)
        thread.start()
        thread.join(timeout=1)
        assert thread.is_alive()  # czeka na blokadę
        store_a.append(upload.id, owner, 0, os.urandom(MiB))
        thread.join(timeout=10)

    assert results == [409]


def test_retention_sweep_removes_stale_uploads(db, owner, tmp_path, frozen_clock):
    from app import retention

    store = UploadStore(db, KEYS, tmp_path)
    upload = store.create(owner, "wywiad.mp4", 10)
    frozen_clock.advance(timedelta(hours=25))

    report = retention.sweep(db, Vault(db, KEYS, tmp_path))

    assert report.uploads_removed == 1
    assert db.get(Upload, upload.id) is None


def test_orphan_upload_directory_removed(db, uploads, owner, tmp_path):
    orphan = tmp_path / "uploads" / str(uuid.uuid4())
    orphan.mkdir(parents=True)
    (orphan / "original.enc.part").write_bytes(b"x")
    kept = uploads.create(owner, "wywiad.mp4", 10)

    removed = Vault(db, KEYS, tmp_path).sweep_orphans(min_age_s=0)

    assert removed == 1
    assert not orphan.exists()
    assert _upload_dir(tmp_path, kept).exists()
