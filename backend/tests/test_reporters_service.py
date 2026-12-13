import numpy as np
import pytest
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from sqlalchemy.exc import IntegrityError

from app import reporters
from app.crypto.keys import KeyProvider
from app.models import ReporterProfile, Role
from tests.factories import make_user

KEYS = KeyProvider(bytes(range(32)))


def _vectors(n: int = 3, seed: int = 0) -> np.ndarray:
    v = np.random.default_rng(seed).normal(size=(n, 512)).astype(np.float32)
    return v / np.linalg.norm(v, axis=1, keepdims=True)


@pytest.fixture
def admin(db):
    return make_user(db, login="admin", role=Role.ADMIN)


def test_profile_roundtrip(db, admin):
    vectors = _vectors()
    profile = reporters.create(
        db, KEYS, name="Anna Reporterka", embeddings=vectors, created_by=admin
    )
    db.commit()

    (loaded,) = reporters.load(db, KEYS, [profile.id])

    assert loaded.id == profile.id
    assert loaded.face.dtype == np.float32
    assert np.array_equal(loaded.face, vectors)
    assert loaded.voice is None
    assert profile.photo_count == 3


def test_embeddings_not_stored_in_plaintext(db, admin):
    vectors = _vectors()
    profile = reporters.create(db, KEYS, name="A", embeddings=vectors, created_by=admin)
    db.commit()
    assert vectors[0, :8].tobytes() not in profile.face_enc
    assert profile.face_enc[:1] == b"\x02"


def test_ciphertext_bound_to_profile(db, admin):
    first = reporters.create(db, KEYS, name="A", embeddings=_vectors(seed=1), created_by=admin)
    second = reporters.create(db, KEYS, name="B", embeddings=_vectors(seed=2), created_by=admin)
    second.face_enc = first.face_enc
    db.commit()

    with pytest.raises(InvalidTag):
        reporters.load(db, KEYS, [second.id])


def test_load_skips_deleted_profiles(db, admin):
    profile = reporters.create(db, KEYS, name="A", embeddings=_vectors(), created_by=admin)
    db.commit()

    assert [p.id for p in reporters.load(db, KEYS, [profile.id, 999])] == [profile.id]


def test_delete_profile(db, admin):
    profile = reporters.create(db, KEYS, name="A", embeddings=_vectors(), created_by=admin)
    db.commit()

    assert reporters.delete(db, profile.id) is True
    db.commit()
    assert db.get(ReporterProfile, profile.id) is None
    assert reporters.delete(db, profile.id) is False


def test_profile_requires_three_photos(db, admin):
    with pytest.raises(IntegrityError):
        reporters.create(db, KEYS, name="A", embeddings=_vectors(2), created_by=admin)
        db.flush()


def _voice(seed: int = 0) -> np.ndarray:
    v = np.random.default_rng(seed).normal(size=192).astype(np.float32)
    return v / np.linalg.norm(v)


def test_voice_roundtrip(db, admin):
    profile = reporters.create(db, KEYS, name="A", embeddings=_vectors(), created_by=admin)
    voice = _voice()

    reporters.set_voice(db, KEYS, profile, voice)
    db.commit()

    (loaded,) = reporters.load(db, KEYS, [profile.id])
    assert loaded.voice.shape == (192,)
    assert np.array_equal(loaded.voice, voice)
    assert loaded.face.shape == (3, 512)
    assert voice[:8].tobytes() not in profile.voice_enc


def test_face_and_voice_ciphertexts_not_swappable(db, admin):
    profile = reporters.create(db, KEYS, name="A", embeddings=_vectors(), created_by=admin)
    reporters.set_voice(db, KEYS, profile, _voice())
    profile.voice_enc = profile.face_enc
    db.commit()

    with pytest.raises(InvalidTag):
        reporters.load(db, KEYS, [profile.id])


def test_old_face_ciphertext_still_loads(db, admin):
    # M4: wersja \x01, AAD = same id profilu.
    vectors = _vectors()
    profile = reporters.create(db, KEYS, name="A", embeddings=vectors, created_by=admin)
    nonce = bytes(12)
    data = AESGCM(KEYS.derive(reporters.PURPOSE)).encrypt(
        nonce, vectors.tobytes(), profile.id.to_bytes(8, "big")
    )
    profile.face_enc = b"\x01" + nonce + data
    db.commit()

    (loaded,) = reporters.load(db, KEYS, [profile.id])

    assert np.array_equal(loaded.face, vectors)


def test_old_ciphertext_not_accepted_as_voice(db, admin):
    profile = reporters.create(db, KEYS, name="A", embeddings=_vectors(), created_by=admin)
    nonce = bytes(12)
    data = AESGCM(KEYS.derive(reporters.PURPOSE)).encrypt(
        nonce, _voice().tobytes(), profile.id.to_bytes(8, "big")
    )
    profile.voice_enc = b"\x01" + nonce + data
    db.commit()

    with pytest.raises(ValueError):
        reporters.load(db, KEYS, [profile.id])
