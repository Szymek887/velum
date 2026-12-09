import io
import json
from datetime import timedelta

import pytest
from sqlalchemy import func, select

from app import analysis_store, jobs, retention
from app.crypto.keys import KeyProvider
from app.models import Job, JobStatus, Role, SpeechSegment, Track
from app.vault.service import Vault
from tests.factories import make_job, make_user
from velum_engine.contract import AnalysisResult, Box, Language, TrackCategory, Word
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
            TrackResult(TrackCategory.TWARZ, [Box(0, 10, 20, 30, 40), Box(1, 12, 20, 30, 40)], 0.9),
            TrackResult(TrackCategory.TABLICA, [Box(5, 777, 555, 60, 20)], 0.7, needs_review=True),
        ],
        segments=[
            Segment(
                speaker="SPEAKER_01",
                is_reporter=False,
                start_ms=0,
                end_ms=2000,
                words=[
                    Word("Nazywam", 0, 400),
                    Word("się", 400, 600),
                    Word("Kowalski", 600, 1200, is_pii=True, pii_type="nazwisko", redacted=True),
                ],
            )
        ],
    )


def _count(db, model) -> int:
    return db.scalar(select(func.count()).select_from(model))


def test_save_and_load_roundtrip(db, vault, job):
    analysis_store.save_result(db, vault, job.id, _result())
    db.commit()

    assert analysis_store.load_tracks(db, vault, job.id) == _result().tracks
    assert analysis_store.load_segments(db, vault, job.id) == _result().segments


def test_segment_language_persisted(db, vault, job):
    result = _result()
    result.segments[0].language = Language.EN
    analysis_store.save_result(db, vault, job.id, result)
    db.commit()

    (row,) = db.scalars(select(SpeechSegment))
    assert row.language == Language.EN
    (segment,) = analysis_store.load_segments(db, vault, job.id)
    assert segment.language == Language.EN


def test_load_segments_accepts_words_without_probability(db, vault, job):
    old_words = [{"text": "Jan", "start_ms": 0, "end_ms": 300, "is_pii": True, "pii_type": "imie"}]
    db.add(
        SpeechSegment(
            job_id=job.id,
            speaker="S1",
            is_reporter=False,
            start_ms=0,
            end_ms=300,
            words_enc=vault.seal(
                job.id, analysis_store.WORDS_CONTEXT, json.dumps(old_words).encode()
            ),
        )
    )
    db.commit()

    (segment,) = analysis_store.load_segments(db, vault, job.id)

    assert segment.words[0].probability is None
    # Segment zapisany przed migracją 0006 nie ma języka.
    assert segment.language is None


def test_frames_and_words_not_stored_in_plaintext(db, vault, job):
    analysis_store.save_result(db, vault, job.id, _result())
    db.commit()

    for track in db.scalars(select(Track)):
        assert b"777" not in track.frames_enc and b"[[" not in track.frames_enc
    for segment in db.scalars(select(SpeechSegment)):
        assert b"Kowalski" not in segment.words_enc


def test_resave_replaces_previous_result(db, vault, job):
    analysis_store.save_result(db, vault, job.id, _result())
    analysis_store.save_result(db, vault, job.id, _result())
    db.commit()

    assert _count(db, Track) == 2
    assert _count(db, SpeechSegment) == 1


def test_retention_sweep_deletes_tracks_and_transcript(db, vault, job, frozen_clock):
    analysis_store.save_result(db, vault, job.id, _result())
    jobs.mark_analyzed(job)
    jobs.approve(job)
    job.status = JobStatus.GOTOWE  # po eksporcie; wcześniej oryginał jest chroniony
    db.commit()
    frozen_clock.advance(timedelta(seconds=job.retention_s + 30))

    report = retention.sweep(db, vault)

    assert report.shredded == 1
    assert _count(db, Track) == 0
    assert _count(db, SpeechSegment) == 0
    assert db.get(Job, job.id) is not None
