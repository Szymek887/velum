"""Profile reporterów: zapis, odczyt i usuwanie zaszyfrowanych wektorów cech (WF-42).

Wektory są szyfrowane AES-256-GCM kluczem wyprowadzonym z klucza głównego (NF-10), z ``id``
profilu jako AAD, więc szyfrogramu nie da się przenieść do innego profilu.
"""

import logging
import os
from collections.abc import Sequence

import numpy as np
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.crypto.keys import KeyProvider
from app.models import ReporterProfile, User
from velum_engine.audio.voice import VOICE_DIM
from velum_engine.contract import ReporterProfile as Profile

logger = logging.getLogger(__name__)

PURPOSE = "reporter-profiles"
VERSION = b"\x01"
NONCE_BYTES = 12
EMBEDDING_DIM = 512  # wektor twarzy; głosu: VOICE_DIM


def _aad(profile_id: int) -> bytes:
    return profile_id.to_bytes(8, "big")


def _seal(keys: KeyProvider, profile_id: int, vectors: np.ndarray) -> bytes:
    data = np.ascontiguousarray(vectors, dtype=np.float32).tobytes()
    nonce = os.urandom(NONCE_BYTES)
    return VERSION + nonce + AESGCM(keys.derive(PURPOSE)).encrypt(nonce, data, _aad(profile_id))


def _unseal(keys: KeyProvider, profile_id: int, token: bytes, dim: int) -> np.ndarray:
    if token[:1] != VERSION:
        raise ValueError("Nieobsługiwana wersja szyfrogramu profilu")
    nonce, ciphertext = token[1 : 1 + NONCE_BYTES], token[1 + NONCE_BYTES :]
    data = AESGCM(keys.derive(PURPOSE)).decrypt(nonce, ciphertext, _aad(profile_id))
    return np.frombuffer(data, dtype=np.float32).reshape(-1, dim).copy()


def create(
    db: Session, keys: KeyProvider, *, name: str, embeddings: np.ndarray, created_by: User
) -> ReporterProfile:
    """Zakłada profil (bez ``commit``); ``embeddings`` ma kształt ``(n, 512)``."""
    profile = ReporterProfile(
        name=name, photo_count=len(embeddings), face_enc=b"", created_by=created_by.id
    )
    db.add(profile)
    db.flush()
    profile.face_enc = _seal(keys, profile.id, embeddings)
    db.flush()
    return profile


def set_voice(db: Session, keys: KeyProvider, profile: ReporterProfile, vector: np.ndarray) -> None:
    """Zapisuje (lub zastępuje) wektor głosu ``(192,)`` profilu (bez ``commit``)."""
    profile.voice_enc = _seal(keys, profile.id, vector)
    db.flush()


def load(db: Session, keys: KeyProvider, ids: Sequence[int]) -> tuple[Profile, ...]:
    """Odszyfrowane profile do analizy; usunięte w międzyczasie są pomijane."""
    if not ids:
        return ()
    rows = {p.id: p for p in db.scalars(select(ReporterProfile).where(ReporterProfile.id.in_(ids)))}
    for missing in sorted(set(ids) - rows.keys()):
        logger.warning("Profil reportera %s nie istnieje; twarze będą maskowane", missing)
    return tuple(
        Profile(
            row.id,
            _unseal(keys, row.id, row.face_enc, EMBEDDING_DIM),
            _unseal(keys, row.id, row.voice_enc, VOICE_DIM)[0] if row.voice_enc else None,
        )
        for pid in ids
        if (row := rows.get(pid)) is not None
    )


def delete(db: Session, profile_id: int) -> bool:
    """Usuwa profil (bez ``commit``); ``False``, gdy go nie było."""
    profile = db.get(ReporterProfile, profile_id)
    if profile is None:
        return False
    db.delete(profile)
    db.flush()
    return True
