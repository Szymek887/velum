import base64
import os
import uuid

import pytest
from cryptography.exceptions import InvalidTag

from app.crypto.keys import MASTER_KEY_ID, KeyProvider, load_master_key

MASTER_KEY = bytes(range(32))


def test_derive_is_deterministic_and_purpose_specific():
    provider = KeyProvider(MASTER_KEY)

    assert provider.key_id == MASTER_KEY_ID
    assert provider.derive("fields") == KeyProvider(MASTER_KEY).derive("fields")
    assert len(provider.derive("fields")) == 32
    assert provider.derive("fields") != provider.derive("vault-kek")
    assert provider.derive("fields") != KeyProvider(MASTER_KEY, key_id="master-v2").derive("fields")


def test_wrap_roundtrip():
    provider = KeyProvider(MASTER_KEY)
    data_key = os.urandom(32)
    job_id = uuid.uuid4()

    wrapped = provider.wrap(data_key, job_id)

    assert data_key not in wrapped
    assert provider.unwrap(wrapped, job_id) == data_key


def test_unwrap_with_other_job_id_fails():
    provider = KeyProvider(MASTER_KEY)
    wrapped = provider.wrap(os.urandom(32), uuid.uuid4())

    with pytest.raises(InvalidTag):
        provider.unwrap(wrapped, uuid.uuid4())


@pytest.mark.parametrize("length", [0, 16, 31, 33, 64])
def test_master_key_must_be_32_bytes(length):
    with pytest.raises(ValueError, match="Klucz główny musi mieć 32 bajty"):
        KeyProvider(bytes(length))


def test_load_master_key_reads_base64_file(tmp_path):
    path = tmp_path / "master.key"
    path.write_text("  " + base64.b64encode(MASTER_KEY).decode() + "\r\n")

    assert load_master_key(path) == MASTER_KEY


def test_load_master_key_missing_file_raises(tmp_path):
    path = tmp_path / "brak.key"

    with pytest.raises(RuntimeError, match="Brak pliku klucza głównego"):
        load_master_key(path)
