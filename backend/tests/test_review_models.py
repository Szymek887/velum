"""Pola przeglądu: zakres klatek ścieżek, podmiana ramek i słów (M6, Task 1)."""

import io

import pytest
from sqlalchemy import select

from app import analysis_store
from app.crypto.keys import KeyProvider
from app.models import JobStatus, Role, SpeechSegment, Track
from app.vault.service import Vault
from tests.factories import make_job, make_user
from velum_engine.contract import AnalysisResult, Box, TrackCategory, Word
from velum_engine.contract import SpeechSegment as Segment
from velum_engine.contract import Track as TrackResult

KEYS = KeyProvider(bytes(range(32)))


@pytest.fixture
def vault(db, tmp_path) -> Vault:
    return Vault(db, KEYS, tmp_path)


@pytest.fixture
def job(db, vault):
    owner = make_user(db, login="operator", role=Role.OPERATOR)
    job = make_job(db, owner=owner, status=JobStatus.ANALIZA)
    vault.create(job)
    vault.write_original(job.id, io.BytesIO(b"oryginal"))
    db.commit()
    return job


def _result() -> AnalysisResult:
    return AnalysisResult(
        tracks=[
            TrackResult(TrackCategory.TWARZ, [Box(3, 10, 20, 30, 40), Box(9, 12, 20, 30, 40)], 0.9)
        ],
        segments=[
            Segment("SPEAKER_00", False, 0, 900, [Word("Jan", 0, 400), Word("Nowak", 400, 900)])
        ],
    )


def test_word_edited_defaults_false():
    assert Word("słowo", 0, 10).edited is False


def test_save_result_sets_frame_range(db, vault, job):
    analysis_store.save_result(db, vault, job.id, _result())
    db.commit()

    row = db.scalars(select(Track)).one()
    assert (row.first_frame, row.last_frame) == (3, 9)
    assert row.tracking is None


def test_replace_boxes_updates_range_and_ciphertext(db, vault, job):
    analysis_store.save_result(db, vault, job.id, _result())
    db.commit()
    row = db.scalars(select(Track)).one()
    before = row.frames_enc

    analysis_store.replace_boxes(db, vault, row, [Box(5, 1, 1, 8, 8), Box(6, 2, 1, 8, 8)])
    db.commit()

    assert row.frames_enc != before
    assert (row.first_frame, row.last_frame) == (5, 6)
    assert analysis_store.track_boxes(vault, row) == [Box(5, 1, 1, 8, 8), Box(6, 2, 1, 8, 8)]


def test_replace_words_roundtrip(db, vault, job):
    analysis_store.save_result(db, vault, job.id, _result())
    db.commit()
    row = db.scalars(select(SpeechSegment)).one()
    words = analysis_store.segment_words(vault, row)
    words[1].redacted, words[1].edited = True, True

    analysis_store.replace_words(db, vault, row, words)
    db.commit()

    assert analysis_store.segment_words(vault, row)[1] == Word(
        "Nowak", 400, 900, redacted=True, edited=True
    )
    assert b"Nowak" not in row.words_enc


def test_words_saved_before_m6_load_without_edited(db, vault, job):
    """Transkrypcja zapisana bez pola ``edited`` (np. przez M5 przed scaleniem) się wczytuje."""
    analysis_store.save_result(db, vault, job.id, _result())
    db.commit()
    row = db.scalars(select(SpeechSegment)).one()
    old = (
        b'[{"text": "Jan", "start_ms": 0, "end_ms": 400, "is_pii": false,'
        b' "pii_type": null, "redacted": false}]'
    )
    row.words_enc = vault.seal(job.id, analysis_store.WORDS_CONTEXT, old)
    db.commit()

    assert analysis_store.segment_words(vault, row) == [Word("Jan", 0, 400)]
