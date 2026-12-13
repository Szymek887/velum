"""Podglądy w workerze (WF-24): wersje, spóźnione rendery, błędy i usuwanie po retencji."""

import io

import av
import numpy as np
import pytest
from sqlalchemy import update

from app import analysis_store, previews, processing, retention
from app.config import get_settings
from app.crypto.keys import KeyProvider
from app.models import Job, JobStatus, Role
from app.vault.service import Vault
from tests.factories import make_job, make_user
from velum_engine.analyzers import NullAudioAnalyzer, NullVideoAnalyzer
from velum_engine.contract import (
    AnalysisResult,
    AudioRedaction,
    Category,
    SpeechSegment,
    Word,
)
from velum_engine.media import probe
from velum_engine.preview import render_previews
from velum_engine.testing import make_media

KEYS = KeyProvider(bytes(range(32)))


@pytest.fixture
def vault(db, tmp_path) -> Vault:
    return Vault(db, KEYS, tmp_path)


def _job(db, vault, *, status=JobStatus.DO_PRZEGLADU, frames=10) -> Job:
    owner = make_user(db, login="operator", role=Role.OPERATOR)
    buf = io.BytesIO()
    make_media(buf, frames=frames)
    buf.seek(0)
    job = make_job(db, owner=owner, status=status, attempt=1, media=probe(buf).to_json())
    vault.create(job)
    vault.write_original(job.id, buf)
    analysis_store.save_result(db, vault, job.id, AnalysisResult())
    db.commit()
    return job


def _reload(db, job) -> Job:
    db.expire_all()
    return db.get(Job, job.id)


def test_first_preview_writes_original_result_and_frames(db, vault):
    job = _job(db, vault)

    previews.run_preview(db, vault, job.id, 0)

    job = _reload(db, job)
    assert job.preview_original and job.preview_result_version == 0
    assert previews.frame_times(vault, job.id) == [i * 40 for i in range(10)]
    with av.open(vault.blob_reader(job.id, previews.ORIGINAL)) as container:
        assert container.streams.video[0].codec_context.name == "h264"


def test_preview_never_writes_plaintext(db, vault, tmp_path):
    job = _job(db, vault)

    previews.run_preview(db, vault, job.id, 0)

    plain = b"".join(_read_all(vault.blob_reader(job.id, previews.ORIGINAL)))
    sample = plain[len(plain) // 2 : len(plain) // 2 + 48]
    for path in tmp_path.rglob("*"):
        if path.is_file():
            assert sample not in path.read_bytes()
            assert b"ftyp" not in path.read_bytes()


def _read_all(reader):
    while chunk := reader.read(1 << 20):
        yield chunk
    reader.close()


def test_old_preview_task_is_skipped(db, vault):
    job = _job(db, vault)
    db.execute(update(Job).where(Job.id == job.id).values(preview_version=2))
    db.commit()
    calls = []

    previews.run_preview(db, vault, job.id, 1, render=lambda *a, **k: calls.append(1) or [])

    assert calls == []


def test_correction_during_render_discards_result(db, vault, _engine):
    job = _job(db, vault)

    def render_overtaken(*args, **kwargs):
        times = render_previews(*args, **kwargs)
        # W trakcie renderu redaktor wprowadza korektę (osobne połączenie z bazą).
        with _engine.begin() as connection:
            connection.execute(update(Job).where(Job.id == job.id).values(preview_version=1))
        return times

    previews.run_preview(db, vault, job.id, 0, render=render_overtaken)

    job = _reload(db, job)
    assert job.preview_original is True
    assert job.preview_result_version is None
    assert not vault.blob_exists(job.id, previews.result_name(0))


def test_new_version_replaces_old_result_file(db, vault):
    job = _job(db, vault)
    previews.run_preview(db, vault, job.id, 0)
    db.execute(update(Job).where(Job.id == job.id).values(preview_version=1))
    db.commit()

    previews.run_preview(db, vault, job.id, 1)

    job = _reload(db, job)
    assert job.preview_result_version == 1
    assert vault.blob_exists(job.id, previews.result_name(1))
    assert not vault.blob_exists(job.id, previews.result_name(0))


def test_preview_failure_keeps_job_in_review(db, vault):
    job = _job(db, vault)

    def broken(*args, **kwargs):
        raise RuntimeError("koder")

    previews.run_preview(db, vault, job.id, 0, render=broken)

    job = _reload(db, job)
    assert job.status == JobStatus.DO_PRZEGLADU
    assert job.preview_error == previews.FAILED
    assert not vault.blob_exists(job.id, previews.result_name(0))


def test_preview_skipped_after_approval(db, vault):
    job = _job(db, vault, status=JobStatus.ZATWIERDZONE)
    calls = []

    previews.run_preview(db, vault, job.id, 0, render=lambda *a, **k: calls.append(1) or [])

    assert calls == []


def test_analysis_requests_preview(db, vault, monkeypatch):
    job = _job(db, vault, status=JobStatus.W_KOLEJCE)
    requested = []
    monkeypatch.setattr(previews, "enqueue_preview", lambda *args: requested.append(args))

    processing.run_analysis(
        db, vault, job.id, 1, analyzers=lambda: (NullVideoAnalyzer(), NullAudioAnalyzer())
    )

    assert _reload(db, job).status == JobStatus.DO_PRZEGLADU
    assert requested == [(job.id, 0)]


def test_preview_deleted_with_job_shred(db, vault, frozen_clock):
    from datetime import timedelta

    from app import jobs

    job = _job(db, vault)
    previews.run_preview(db, vault, job.id, 0)
    job = _reload(db, job)
    jobs.approve(job)
    job.status = JobStatus.GOTOWE
    db.commit()
    frozen_clock.advance(timedelta(seconds=job.retention_s + 30))

    retention.sweep(db, vault)

    assert not list((vault.root / "vault").rglob("*.enc"))


class _SilentVoice:
    def convert(self, mono16k, speaker):
        return np.zeros_like(mono16k)


def _rms(samples, rate, start_ms, end_ms) -> float:
    part = samples[start_ms * rate // 1000 : end_ms * rate // 1000]
    return float(np.sqrt(np.mean(part**2)))


def test_result_preview_has_audio_changes_from_render(db, vault, monkeypatch):
    """M5: podgląd wyniku wycina słowa i zmienia głos osób postronnych jak render (WF-24)."""
    job = _job(db, vault, frames=50)
    job.categories = [Category.TWARZE.value, Category.GLOS.value]
    job.audio_redaction = AudioRedaction.CISZA
    segments = [
        SpeechSegment(
            "SPEAKER_00",
            True,
            0,
            800,
            [Word("Jan", 100, 300), Word("Kowalski", 300, 600, True, "nazwisko", True)],
        ),
        SpeechSegment("SPEAKER_01", False, 1200, 1800, [Word("dzień", 1200, 1600)]),
    ]
    analysis_store.save_result(db, vault, job.id, AnalysisResult(segments=segments))
    db.commit()
    methods = []

    def converter(settings):
        methods.append(settings.voice_method)
        return _SilentVoice()

    monkeypatch.setattr(previews, "make_converter", converter)

    previews.run_preview(db, vault, job.id, 0)

    assert _reload(db, job).preview_result_version == 0
    with av.open(vault.blob_reader(job.id, previews.result_name(0))) as container:
        rate = container.streams.audio[0].codec_context.sample_rate
        samples = np.concatenate([f.to_ndarray().mean(axis=0) for f in container.decode(audio=0)])
    assert _rms(samples, rate, 350, 550) < 0.005  # wycięte słowo reportera
    assert _rms(samples, rate, 1300, 1700) < 0.005  # głos osoby postronnej (atrapa: cisza)
    assert _rms(samples, rate, 100, 250) > 0.03  # reszta mowy reportera bez zmian
    assert methods == [get_settings().voice_method]
