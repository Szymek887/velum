"""Śledzenie ręcznych masek w workerze (WF-25): wynik, błędy, spóźnione zlecenia i watchdog."""

import io
from datetime import timedelta

import pytest
from sqlalchemy import select

from app import analysis_store, clock, review, tracking
from app.crypto.keys import KeyProvider
from app.models import Job, JobStatus, Role, Track
from app.vault.service import Vault
from tests.factories import make_job, make_user
from velum_engine.contract import AnalysisResult, Box, TrackingState
from velum_engine.media import probe
from velum_engine.testing import make_media

KEYS = KeyProvider(bytes(range(32)))


@pytest.fixture
def vault(db, tmp_path) -> Vault:
    return Vault(db, KEYS, tmp_path)


@pytest.fixture
def job(db, vault):
    owner = make_user(db, login="operator", role=Role.OPERATOR)
    buf = io.BytesIO()
    make_media(buf, frames=25)
    buf.seek(0)
    job = make_job(
        db, owner=owner, status=JobStatus.DO_PRZEGLADU, attempt=1, media=probe(buf).to_json()
    )
    vault.create(job)
    vault.write_original(job.id, buf)
    analysis_store.save_result(db, vault, job.id, AnalysisResult())
    db.commit()
    return job


def _manual(db, vault, job, *, last: int = 20) -> Track:
    row, _ = review.add_manual(db, vault, review.media(job), job.id, Box(2, 100, 100, 40, 40), last)
    db.commit()
    return row


class FakeFollow:
    """Atrapa ``follow``: przesuwa ramkę o 1 px na klatkę do ``until``."""

    def __init__(self, error: Exception | None = None) -> None:
        self.calls: list[dict] = []
        self.error = error

    def __call__(self, source, info, start, *, until, backward=False, hold_to_end=False, **_):
        self.calls.append(
            {"start": start, "until": until, "backward": backward, "hold": hold_to_end}
        )
        if self.error:
            raise self.error
        step = -1 if backward else 1
        frames = range(start.frame, until + step, step)
        return sorted(
            (Box(f, start.x + (f - start.frame), start.y, start.w, start.h) for f in frames),
            key=lambda b: b.frame,
        )


def _run(db, vault, job, row, follow, previews=None):
    tracking.run_tracking(
        db,
        vault,
        job.id,
        row.id,
        row.tracking_at.isoformat(),
        follow=follow,
        enqueue_preview=(previews.append if previews is not None else lambda *a: None),
    )
    db.expire_all()
    return db.get(Track, row.id)


def test_track_task_extends_manual_track(db, vault, job):
    row = _manual(db, vault, job)
    follow = FakeFollow()

    row = _run(db, vault, job, row, follow)

    assert row.tracking == TrackingState.GOTOWE
    assert (row.first_frame, row.last_frame) == (2, 20)
    assert follow.calls[0]["until"] == 20 and follow.calls[0]["hold"] is False
    assert analysis_store.track_boxes(vault, row)[5] == Box(7, 105, 100, 40, 40)


def test_track_task_bumps_preview_version(db, vault, job):
    row = _manual(db, vault, job)
    version_before = db.get(Job, job.id).preview_version
    previews: list = []

    tracking.run_tracking(
        db,
        vault,
        job.id,
        row.id,
        row.tracking_at.isoformat(),
        follow=FakeFollow(),
        enqueue_preview=lambda job_id, version: previews.append((job_id, version)),
    )

    db.expire_all()
    assert db.get(Job, job.id).preview_version == version_before + 1
    assert previews == [(job.id, version_before + 1)]


def test_range_extension_tracks_both_ways_and_holds(db, vault, job):
    row = _manual(db, vault, job, last=2)  # bez śledzenia: jedna ramka w klatce 2
    assert row.tracking is None
    review.change_range(db, vault, review.media(job), row, 0, 10)
    db.commit()
    follow = FakeFollow()

    row = _run(db, vault, job, row, follow)

    assert [(c["backward"], c["until"], c["hold"]) for c in follow.calls] == [
        (False, 10, True),
        (True, 0, True),
    ]
    assert [b.frame for b in analysis_store.track_boxes(vault, row)] == list(range(0, 11))
    assert (row.tracking_first, row.tracking_last) == (None, None)


def test_track_task_failure_marks_error_and_keeps_start_box(db, vault, job):
    row = _manual(db, vault, job)

    row = _run(db, vault, job, row, FakeFollow(error=RuntimeError("dekoder")))

    assert row.tracking == TrackingState.BLAD
    assert analysis_store.track_boxes(vault, row) == [Box(2, 100, 100, 40, 40)]


def test_tracking_after_approval_is_ignored(db, vault, job):
    row = _manual(db, vault, job)
    stored = db.get(Job, job.id)
    stored.status = JobStatus.ZATWIERDZONE
    db.commit()
    follow = FakeFollow()

    row = _run(db, vault, job, row, follow)

    assert follow.calls == []
    assert analysis_store.track_boxes(vault, row) == [Box(2, 100, 100, 40, 40)]


def test_outdated_request_is_ignored(db, vault, job):
    row = _manual(db, vault, job)
    old_request = row.tracking_at.isoformat()
    row.tracking_at = clock.utcnow() + timedelta(seconds=5)  # nowe zlecenie dla tej ścieżki
    db.commit()
    follow = FakeFollow()

    tracking.run_tracking(
        db, vault, job.id, row.id, old_request, follow=follow, enqueue_preview=lambda *a: None
    )

    assert follow.calls == []


def test_stale_tracking_marked_error(db, vault, job, frozen_clock):
    row = _manual(db, vault, job)
    row.tracking_seen_at = clock.utcnow()
    db.commit()
    frozen_clock.advance(timedelta(seconds=301))

    assert tracking.mark_stale(db, clock.utcnow()) == 1

    db.expire_all()
    assert db.get(Track, row.id).tracking == TrackingState.BLAD
    assert not review.tracking_pending(db, job.id)


def test_fresh_tracking_not_marked_stale(db, vault, job, frozen_clock):
    _manual(db, vault, job)
    frozen_clock.advance(timedelta(seconds=60))

    assert tracking.mark_stale(db, clock.utcnow()) == 0
    assert db.scalars(select(Track.tracking)).one() == TrackingState.W_TOKU
