import io
from datetime import timedelta

import av
import numpy as np
import pytest
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app import analysis_store, processing
from app.crypto.keys import KeyProvider
from app.models import AuditLog, Job, JobStatus, ResultFile, Role
from app.vault.service import Vault
from tests.factories import make_job, make_user
from velum_engine.contract import AnalysisResult, Box, TrackCategory, VideoCodec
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


def _approved(db, vault, owner, *, tracks=(), attempt: int = 2, **media_args) -> Job:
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
