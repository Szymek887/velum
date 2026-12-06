import io
import os
import shutil

import pytest
from cryptography.exceptions import InvalidTag

from app.crypto.keys import KeyProvider
from app.models import Role, VaultEntry
from app.vault.service import Vault, VaultNotFoundError
from app.vault.stream import MAGIC, aad_for, decrypt_stream
from tests.factories import make_job, make_user

KEYS = KeyProvider(bytes(range(32)))


@pytest.fixture
def vault(db, tmp_path) -> Vault:
    return Vault(db, KEYS, tmp_path)


@pytest.fixture
def owner(db):
    return make_user(db, login="operator", role=Role.OPERATOR)


def _job_with_vault(db, vault, owner):
    job = make_job(db, owner=owner)
    vault.create(job)
    db.commit()
    return job


def _read(chunks) -> bytes:
    return b"".join(chunks)


def test_create_stores_only_wrapped_key(db, vault, owner):
    job = make_job(db, owner=owner)

    entry = vault.create(job)
    db.commit()

    assert entry.algorithm == "AES-256-GCM"
    assert len(KEYS.unwrap(entry.wrapped_key, job.id)) == 32
    assert job.key_id == KEYS.key_id


def test_create_twice_is_rejected(db, vault, owner):
    job = _job_with_vault(db, vault, owner)

    with pytest.raises(ValueError, match="Sejf zadania już istnieje"):
        vault.create(job)


def test_original_roundtrip(db, vault, owner):
    job = _job_with_vault(db, vault, owner)
    data = os.urandom(5 * 1024 * 1024 // 2)

    entry = vault.write_original(job.id, io.BytesIO(data))
    db.commit()

    assert entry.encrypted_blob_path == f"vault/{job.id}/original.enc"
    assert len(entry.iv) == 7
    assert len(entry.auth_tag) == 16
    assert _read(vault.open_original(job.id)) == data


def test_original_on_disk_is_unreadable_without_key(db, vault, owner, tmp_path):
    job = _job_with_vault(db, vault, owner)
    data = b"Jan Kowalski, ul. Polna 1, tel. 600 100 200. " * 50_000

    entry = vault.write_original(job.id, io.BytesIO(data))

    on_disk = (tmp_path / entry.encrypted_blob_path).read_bytes()
    assert on_disk.startswith(MAGIC)
    assert b"Jan Kowalski" not in on_disk
    assert data[1000:1100] not in on_disk


def test_each_job_has_its_own_key(db, vault, owner, tmp_path):
    job_a = _job_with_vault(db, vault, owner)
    job_b = _job_with_vault(db, vault, owner)
    entry_a = vault.write_original(job_a.id, io.BytesIO(b"oryginal A"))
    entry_b = db.get(VaultEntry, job_b.id)
    key_b = KEYS.unwrap(entry_b.wrapped_key, job_b.id)

    with (
        (tmp_path / entry_a.encrypted_blob_path).open("rb") as src,
        pytest.raises(InvalidTag),
    ):
        _read(decrypt_stream(key_b, aad_for(job_a.id, "original"), src))


def test_intermediate_blob_roundtrip(db, vault, owner):
    job = _job_with_vault(db, vault, owner)

    vault.write_blob(job.id, "audio_16k", io.BytesIO(b"dane posrednie"))

    assert _read(vault.read_blob(job.id, "audio_16k")) == b"dane posrednie"


def test_blob_does_not_overwrite_original(db, vault, owner):
    job = _job_with_vault(db, vault, owner)
    vault.write_original(job.id, io.BytesIO(b"oryginal"))

    vault.write_blob(job.id, "original", io.BytesIO(b"posredni"))

    assert _read(vault.open_original(job.id)) == b"oryginal"
    assert _read(vault.read_blob(job.id, "original")) == b"posredni"


@pytest.mark.parametrize("name", ["../x", "a/b", "", "A", "x" * 65, "..", "a.b"])
def test_blob_name_cannot_escape_job_directory(db, vault, owner, name):
    job = _job_with_vault(db, vault, owner)

    with pytest.raises(ValueError):
        vault.write_blob(job.id, name, io.BytesIO(b"x"))
    with pytest.raises(ValueError):
        vault.read_blob(job.id, name)


def test_operations_without_vault_entry_raise_not_found(db, vault, owner):
    job = make_job(db, owner=owner)

    with pytest.raises(VaultNotFoundError):
        vault.write_original(job.id, io.BytesIO(b"x"))
    with pytest.raises(VaultNotFoundError):
        vault.open_original(job.id)
    with pytest.raises(VaultNotFoundError):
        vault.write_blob(job.id, "audio", io.BytesIO(b"x"))
    with pytest.raises(VaultNotFoundError):
        vault.read_blob(job.id, "audio")


def test_open_original_before_write_raises_not_found(db, vault, owner):
    job = _job_with_vault(db, vault, owner)

    with pytest.raises(VaultNotFoundError):
        vault.open_original(job.id)


def test_shred_makes_data_unrecoverable(db, vault, owner, tmp_path):
    job = _job_with_vault(db, vault, owner)
    vault.write_original(job.id, io.BytesIO(b"oryginal"))
    vault.write_blob(job.id, "audio", io.BytesIO(b"posredni"))
    db.commit()

    assert vault.shred(job.id) is True

    db.expire_all()
    assert db.get(VaultEntry, job.id) is None
    assert not (tmp_path / "vault" / str(job.id)).exists()
    with pytest.raises(VaultNotFoundError):
        vault.open_original(job.id)
    with pytest.raises(VaultNotFoundError):
        vault.read_blob(job.id, "audio")


def test_shred_without_entry_returns_false(db, vault, owner):
    job = make_job(db, owner=owner)

    assert vault.shred(job.id) is False


def test_shred_removes_key_even_if_file_deletion_fails(db, vault, owner, tmp_path, monkeypatch):
    job = _job_with_vault(db, vault, owner)
    vault.write_original(job.id, io.BytesIO(b"oryginal"))
    db.commit()
    job_dir = tmp_path / "vault" / str(job.id)

    def failing_rmtree(*args, **kwargs):
        raise OSError("dysk niedostępny")

    with monkeypatch.context() as patch:
        patch.setattr(shutil, "rmtree", failing_rmtree)
        assert vault.shred(job.id) is True

    db.expire_all()
    assert db.get(VaultEntry, job.id) is None
    assert job_dir.exists()

    assert vault.sweep_orphans(min_age_s=0) == 1
    assert not job_dir.exists()


def test_sweep_orphans_keeps_directories_with_entry(db, vault, owner, tmp_path):
    job = _job_with_vault(db, vault, owner)
    vault.write_original(job.id, io.BytesIO(b"oryginal"))
    db.commit()

    assert vault.sweep_orphans(min_age_s=0) == 0
    assert (tmp_path / "vault" / str(job.id) / "original.enc").exists()


def test_sweep_orphans_spares_recent_directories(db, vault, owner, tmp_path):
    # Wpis sejfu może być jeszcze niezatwierdzony w innej transakcji (zapis w toku).
    job = _job_with_vault(db, vault, owner)
    vault.write_original(job.id, io.BytesIO(b"oryginal"))
    db.commit()
    db.delete(db.get(VaultEntry, job.id))
    db.commit()

    assert vault.sweep_orphans() == 0
    assert (tmp_path / "vault" / str(job.id)).exists()


def test_sweep_orphans_without_vault_directory(vault):
    assert vault.sweep_orphans(min_age_s=0) == 0


def test_no_plaintext_temp_files(db, vault, owner, tmp_path):
    job = _job_with_vault(db, vault, owner)

    vault.write_original(job.id, io.BytesIO(os.urandom(3 * 1024 * 1024)))

    assert [p.name for p in (tmp_path / "vault" / str(job.id)).iterdir()] == ["original.enc"]
