import io
from datetime import timedelta

import av
import numpy as np
import pytest
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app import analysis_store, jobs, processing
from app.crypto.keys import KeyProvider
from app.models import AuditLog, Job, JobStatus, ResultFile, Role
from app.vault.service import Vault
from tests.factories import make_job, make_user
from velum_engine.analyzers import NullVideoAnalyzer
from velum_engine.contract import (
    NO_VISUAL,
    AnalysisResult,
    AudioCodec,
    Box,
    Category,
    Container,
    Language,
    TrackCategory,
    VideoCodec,
    Word,
)
from velum_engine.contract import SpeechSegment as Segment
from velum_engine.contract import Track as TrackResult
from velum_engine.media import probe
from velum_engine.testing import make_media

KEYS = KeyProvider(bytes(range(32)))


@pytest.fixture
def vault(db, tmp_path) -> Vault:
    return Vault(db, KEYS, tmp_path)


@pytest.fixture
def owner(db):
    return make_user(db, login="operator", role=Role.OPERATOR)


def _approved(
    db, vault, owner, *, tracks=(), attempt: int = 2, categories=None, **media_args
) -> Job:
    buf = io.BytesIO()
    make_media(buf, **media_args)
    buf.seek(0)
    info = probe(buf)
    job = make_job(
        db,
        owner=owner,
        status=JobStatus.ZATWIERDZONE,
        attempt=attempt,
        media=info.to_json(),
        source="wywiad_rynek_0312." + ("mov" if media_args.get("fmt") == "mov" else "mp4"),
        container=info.container,
        video_codec=info.video_codec,
        width=info.width,
        height=info.height,
        **({"categories": categories} if categories else {}),
    )
    vault.create(job)
    vault.write_original(job.id, buf)
    analysis_store.save_result(db, vault, job.id, AnalysisResult(tracks=list(tracks)))
    db.commit()
    return job


def _audit(db, action: str) -> list[AuditLog]:
    return list(db.scalars(select(AuditLog).where(AuditLog.action == action)))


def test_render_produces_same_parameters(db, vault, owner, tmp_path, frozen_clock):
    face = TrackResult(TrackCategory.TWARZ, [Box(f, 100, 100, 200, 200) for f in range(12)], 0.9)
    job = _approved(
        db,
        vault,
        owner,
        tracks=[face],
        fmt="mov",
        video="libx265",
        width=3840,
        height=2160,
        frames=12,
    )

    processing.run_render(db, vault, job.id, 2)

    db.expire_all()
    job = db.get(Job, job.id)
    assert job.status == JobStatus.GOTOWE
    result = db.get(ResultFile, job.id)
    path = tmp_path / result.path
    assert result.size_bytes == path.stat().st_size
    with path.open("rb") as f:
        info = probe(f)
    assert (info.container.value, info.video_codec, info.width, info.height) == (
        "mov",
        VideoCodec.H265,
        3840,
        2160,
    )
    assert info.frame_count == 12
    assert result.filename == "wywiad_rynek_0312_anon_20261205.mov"
    assert len(_audit(db, "job.exported")) == 1


def test_result_name_uses_warsaw_date(db, vault, owner, frozen_clock):
    frozen_clock.advance(timedelta(hours=11, minutes=30))  # 23:30 UTC = 00:30 w Warszawie
    job = _approved(db, vault, owner)

    processing.run_render(db, vault, job.id, 2)

    assert db.get(ResultFile, job.id).filename == "wywiad_rynek_0312_anon_20261206.mp4"


def test_render_applies_saved_tracks(db, vault, owner, tmp_path):
    face = TrackResult(TrackCategory.TWARZ, [Box(f, 200, 200, 100, 100) for f in range(10)], 0.9)
    job = _approved(db, vault, owner, tracks=[face], frames=10)

    processing.run_render(db, vault, job.id, 2)

    path = tmp_path / db.get(ResultFile, job.id).path
    with av.open(str(path)) as container:
        frame = next(container.decode(video=0))
    luma = frame.to_ndarray(format="yuv420p")[: frame.height]  # płaszczyzna Y
    assert np.abs(luma[210:290, 210:290].astype(int) - 16).max() <= 3


def test_unapproved_job_never_rendered(db, vault, owner, tmp_path):
    job = _approved(db, vault, owner)
    job.status = JobStatus.DO_PRZEGLADU
    db.commit()

    processing.run_render(db, vault, job.id, 2)

    db.expire_all()
    assert db.get(Job, job.id).status == JobStatus.DO_PRZEGLADU
    assert db.get(ResultFile, job.id) is None
    assert not (tmp_path / "results").exists()


def test_stale_render_attempt_does_nothing(db, vault, owner):
    job = _approved(db, vault, owner, attempt=3)

    processing.run_render(db, vault, job.id, 2)

    db.expire_all()
    assert db.get(Job, job.id).status == JobStatus.ZATWIERDZONE


def test_failed_render_leaves_no_result_file(db, vault, owner, tmp_path):
    job = _approved(db, vault, owner)
    original = tmp_path / "vault" / str(job.id) / "original.enc"
    original.write_bytes(original.read_bytes()[:200])

    processing.run_render(db, vault, job.id, 2)

    db.expire_all()
    job = db.get(Job, job.id)
    assert job.status == JobStatus.BLAD
    assert _audit(db, "job.failed")[0].details == {"stage": "render"}
    assert db.get(ResultFile, job.id) is None
    results = tmp_path / "results" / str(job.id)
    assert not results.exists() or not any(results.iterdir())


def test_redelivered_render_of_running_attempt_is_ignored(db, vault, owner, tmp_path):
    job = _approved(db, vault, owner)
    job.status = JobStatus.EKSPORT
    db.commit()

    processing.run_render(db, vault, job.id, 2)

    db.expire_all()
    assert db.get(Job, job.id).status == JobStatus.EKSPORT
    assert not (tmp_path / "results").exists()


def test_long_source_name_still_renders(db, vault, owner, tmp_path, frozen_clock):
    # Nazwa źródła może mieć 255 znaków; polskie litery zajmują po 2 bajty w nazwie pliku.
    job = _approved(db, vault, owner)
    job.source = "ż" * 251 + ".mp4"
    db.commit()

    processing.run_render(db, vault, job.id, 2)

    db.expire_all()
    assert db.get(Job, job.id).status == JobStatus.GOTOWE
    result = db.get(ResultFile, job.id)
    assert len(result.filename) <= 255
    assert result.filename.endswith("_anon_20261205.mp4")
    assert (tmp_path / result.path).name == "result.mp4"


def test_stale_failed_render_keeps_newer_result(db, vault, owner, tmp_path, _engine, monkeypatch):
    job = _approved(db, vault, owner)
    newer = tmp_path / "results" / str(job.id) / "3" / "result.mp4"

    def render_overtaken(source, info, tracks, style, dst, **kwargs):
        # W trakcie tej próby watchdog zlecił nową, która zdążyła zapisać wynik.
        newer.parent.mkdir(parents=True, exist_ok=True)
        newer.write_bytes(b"wynik nowszej proby")
        with Session(_engine) as other:
            other.execute(update(Job).where(Job.id == job.id).values(attempt=3))
            other.commit()
        raise RuntimeError("awaria starej próby")

    monkeypatch.setattr(processing, "render", render_overtaken)

    processing.run_render(db, vault, job.id, 2)

    assert newer.read_bytes() == b"wynik nowszej proby"
    db.expire_all()
    assert db.get(Job, job.id).status == JobStatus.EKSPORT


def test_superseded_render_does_not_touch_newer_attempt(
    db, vault, owner, tmp_path, _engine, monkeypatch
):
    job = _approved(db, vault, owner)
    newer = tmp_path / "results" / str(job.id) / "3" / "result.mp4.part"

    def render_overtaken(source, info, tracks, style, dst, **kwargs):
        # Stara próba kończy render, ale w międzyczasie watchdog zlecił nową, która już pisze.
        newer.parent.mkdir(parents=True, exist_ok=True)
        newer.write_bytes(b"nowsza proba w toku")
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(b"wynik starej proby")
        with Session(_engine) as other:
            other.execute(
                update(Job).where(Job.id == job.id).values(attempt=3, status=JobStatus.EKSPORT)
            )
            other.commit()

    monkeypatch.setattr(processing, "render", render_overtaken)

    processing.run_render(db, vault, job.id, 2)

    assert newer.read_bytes() == b"nowsza proba w toku"
    assert not (tmp_path / "results" / str(job.id) / "2").exists()
    db.expire_all()
    assert db.get(ResultFile, job.id) is None


def test_render_removes_leftovers_of_older_attempts(db, vault, owner, tmp_path):
    job = _approved(db, vault, owner)
    leftover = tmp_path / "results" / str(job.id) / "1" / "result.mp4.part"
    leftover.parent.mkdir(parents=True)
    leftover.write_bytes(b"po zabitym workerze")

    processing.run_render(db, vault, job.id, 2)

    db.expire_all()
    result = db.get(ResultFile, job.id)
    assert result.path == f"results/{job.id}/2/result.mp4"
    assert [p.name for p in (tmp_path / "results" / str(job.id)).iterdir()] == ["2"]


class FakeSpeech:
    """Atrapa analizy mowy: osoba postronna podaje PESEL (wycięty) i dziękuje."""

    def analyze(self, source, info, config, progress, visual=NO_VISUAL):
        progress(1.0)
        text = "mój PESEL to 850 312 044 17 dziękuję".split()
        words = [
            Word(w, i * 200, (i + 1) * 200, is_pii=3 <= i <= 6, redacted=3 <= i <= 6)
            for i, w in enumerate(text)
        ]
        return [Segment("SPEAKER_00", False, 0, 1600, words, language=Language.PL)]


class RecordingVoice:
    def __init__(self) -> None:
        self.speakers: list[str] = []

    def convert(self, mono16k, speaker):
        self.speakers.append(speaker)
        return np.zeros_like(mono16k)


def _analyzed_and_approved(db, vault, owner, media=None, **overrides) -> Job:
    buf = io.BytesIO()
    make_media(buf, **{"frames": 50, **(media or {})})
    buf.seek(0)
    info = probe(buf)
    job = make_job(
        db, owner=owner, attempt=1, media=info.to_json(), **{"source": "wywiad.mp4", **overrides}
    )
    vault.create(job)
    vault.write_original(job.id, buf)
    db.commit()
    processing.run_analysis(
        db, vault, job.id, 1, analyzers=lambda: (NullVideoAnalyzer(), FakeSpeech())
    )
    db.expire_all()
    job = db.get(Job, job.id)
    assert job.status == JobStatus.DO_PRZEGLADU
    jobs.approve(job)
    job.attempt = 2
    db.commit()
    return job


def test_render_job_with_voice_writes_subtitles(db, vault, owner, tmp_path):
    job = _analyzed_and_approved(db, vault, owner)
    voice = RecordingVoice()

    processing.run_render(db, vault, job.id, 2, voice=lambda settings: voice)

    db.expire_all()
    assert db.get(Job, job.id).status == JobStatus.GOTOWE
    result = db.get(ResultFile, job.id)
    srt = tmp_path / result.subtitles_path
    txt = srt.with_suffix(".txt")
    assert (srt.name, srt.parent) == ("result.srt", (tmp_path / result.path).parent)
    for path in (srt, txt):
        content = path.read_text(encoding="utf-8")
        assert "Mówca 1: mój PESEL to [usunięto] dziękuję" in content
        assert "850" not in content and "SPEAKER" not in content
    # Głos osoby postronnej zmieniony konwerterem z ustawień workera.
    assert voice.speakers and set(voice.speakers) == {"SPEAKER_00"}


@pytest.mark.parametrize("audio", ["aac", None])
def test_voice_job_without_speech_has_no_subtitles(db, vault, owner, tmp_path, audio):
    # Kategoria Głos, ale bez ścieżki dźwiękowej albo bez wykrytej mowy: napisów nie ma.
    job = _approved(db, vault, owner, audio=audio)

    processing.run_render(db, vault, job.id, 2)

    db.expire_all()
    assert db.get(Job, job.id).status == JobStatus.GOTOWE
    result = db.get(ResultFile, job.id)
    assert result.subtitles_path is None
    assert not list((tmp_path / result.path).parent.glob("result.s*"))
    assert not list((tmp_path / result.path).parent.glob("*.txt"))


def test_render_without_voice_category_has_no_subtitles(db, vault, owner, tmp_path):
    job = _approved(db, vault, owner, categories=["twarze"])

    def fail(settings):
        raise AssertionError("bez kategorii Głos konwerter nie jest potrzebny")

    processing.run_render(db, vault, job.id, 2, voice=fail)

    db.expire_all()
    result = db.get(ResultFile, job.id)
    assert result.subtitles_path is None
    assert not list((tmp_path / result.path).parent.glob("result.s*"))


def test_render_mp3_with_voice_keeps_audio_parameters(db, vault, owner, tmp_path):
    # T-23 w workerze: MP3 z kategorią Głos jest kodowane ponownie tym samym kodekiem,
    # z tą samą częstotliwością próbkowania i liczbą kanałów, a napisy są zapisane.
    media = {"fmt": "mp3", "video": None, "audio": "libmp3lame", "audio_rate": 44_100}
    job = _analyzed_and_approved(
        db,
        vault,
        owner,
        media=media,
        source="audio.mp3",
        container=Container.MP3,
        video_codec=VideoCodec.BRAK,
        audio_codec=AudioCodec.MP3,
        width=None,
        height=None,
        categories=[Category.GLOS.value],
    )
    voice = RecordingVoice()

    processing.run_render(db, vault, job.id, 2, voice=lambda settings: voice)

    db.expire_all()
    assert db.get(Job, job.id).status == JobStatus.GOTOWE
    result = db.get(ResultFile, job.id)
    assert result.filename.endswith(".mp3")
    with open(tmp_path / result.path, "rb") as f:
        out = probe(f)
    # Nazwa dekodera PyAV zależy od wersji FFmpeg (mp3 lub mp3float), więc kodek sprawdza probe.
    assert out.container == Container.MP3 and out.video_codec == VideoCodec.BRAK
    assert out.audio_codec == AudioCodec.MP3
    with av.open(str(tmp_path / result.path)) as container:
        stream = container.streams.audio[0]
        assert (stream.sample_rate, stream.channels) == (44_100, 2)
    srt = tmp_path / result.subtitles_path
    assert "[usunięto]" in srt.read_text(encoding="utf-8")
    assert "[usunięto]" in srt.with_suffix(".txt").read_text(encoding="utf-8")
    assert set(voice.speakers) == {"SPEAKER_00"}
