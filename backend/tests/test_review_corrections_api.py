"""Korekty redaktora w przeglądzie (WF-25, T-12) i blokada zatwierdzenia w trakcie śledzenia."""

import av
import numpy as np
import pytest
from sqlalchemy import select

from app import analysis_store, processing
from app.api.jobs import get_render_enqueue
from app.api.review import get_preview_enqueue, get_track_enqueue
from app.models import AuditLog, Job, ResultFile, Role, SpeechSegment, Track
from app.vault.service import get_vault
from tests.factories import log_in, make_user
from tests.test_review_read_api import reviewable
from velum_engine.contract import (
    AnalysisResult,
    Box,
    TrackCategory,
    TrackingState,
    TrackSource,
    Word,
)
from velum_engine.contract import SpeechSegment as Segment
from velum_engine.contract import Track as TrackResult

BACKGROUND, MASK = 96, 16  # jasność tła materiału testowego i maski z wypełnieniem


@pytest.fixture
def operator(db):
    return make_user(db, login="operator", role=Role.OPERATOR)


@pytest.fixture
def redaktor(db):
    return make_user(db, login="redaktor", role=Role.REDAKTOR)


@pytest.fixture
def queued(client):
    calls: dict[str, list] = {"track": [], "preview": [], "render": []}
    overrides = client.app.dependency_overrides
    overrides[get_track_enqueue] = lambda: lambda *args: calls["track"].append(args)
    overrides[get_preview_enqueue] = lambda: lambda *args: calls["preview"].append(args)
    overrides[get_render_enqueue] = lambda: lambda *args: calls["render"].append(args)
    return calls


def _result() -> AnalysisResult:
    wrong = TrackResult(TrackCategory.TWARZ, [Box(f, 200, 200, 100, 100) for f in range(25)], 0.6)
    return AnalysisResult(
        tracks=[wrong],
        segments=[
            Segment(
                "SPEAKER_00",
                False,
                0,
                900,
                [Word("Jan", 0, 400), Word("Nowak", 400, 900, True, "nazwisko", True)],
            )
        ],
    )


@pytest.fixture
def job(db, operator):
    return reviewable(db, operator, result=_result())


@pytest.fixture
def editor(client, redaktor):
    assert log_in(client, "redaktor").status_code == 200
    return client


def _track(db) -> Track:
    return db.scalars(select(Track).where(Track.source == TrackSource.AUTO)).one()


def _audit(db) -> list[AuditLog]:
    return list(db.scalars(select(AuditLog).where(AuditLog.action == "job.corrected")))


def _render_luma(db, job: Job, frame_index: int) -> np.ndarray:
    vault = get_vault(db)
    db.expire_all()
    job = db.get(Job, job.id)
    processing.run_render(db, vault, job.id, job.attempt)
    path = vault.root / db.get(ResultFile, job.id).path
    with av.open(str(path)) as container:
        for index, frame in enumerate(container.decode(video=0)):
            if index == frame_index:
                return frame.to_ndarray(format="yuv420p")[: frame.height]
    raise AssertionError("brak klatki")


def _finish_tracking(db) -> None:
    for row in db.scalars(select(Track).where(Track.tracking == TrackingState.W_TOKU)):
        row.tracking = TrackingState.GOTOWE
    db.commit()


def test_disable_track_excludes_it_from_render(db, editor, job, queued):
    """T-12: wyłączona błędna maska nie trafia do wyniku."""
    track = _track(db)

    response = editor.patch(f"/api/jobs/{job.id}/tracks/{track.id}", json={"enabled": False})

    assert response.status_code == 200, response.text
    assert response.json()["enabled"] is False
    assert editor.post(f"/api/jobs/{job.id}/approve").status_code == 200
    luma = _render_luma(db, job, 0)
    assert np.abs(luma[210:290, 210:290].astype(int) - BACKGROUND).max() <= 6


def test_manual_track_is_masked_after_approval(db, editor, job, queued):
    """T-12: ręczna maska (np. na identyfikatorze) jest w wyniku po zatwierdzeniu."""
    response = editor.post(
        f"/api/jobs/{job.id}/tracks", json={"frame": 0, "x": 600, "y": 400, "w": 120, "h": 60}
    )

    assert response.status_code == 201, response.text
    body = response.json()
    assert (body["category"], body["source"], body["tracking"]) == ("recznie", "redaktor", "w_toku")
    assert queued["track"] and queued["track"][0][:2] == (job.id, body["id"])
    _finish_tracking(db)
    assert editor.post(f"/api/jobs/{job.id}/approve").status_code == 200
    luma = _render_luma(db, job, 0)
    assert np.abs(luma[410:450, 610:710].astype(int) - MASK).max() <= 3


def test_export_impossible_before_approval(db, editor, job, queued):
    track = _track(db)
    editor.patch(f"/api/jobs/{job.id}/tracks/{track.id}", json={"enabled": False})

    assert editor.get(f"/api/jobs/{job.id}/result").status_code == 404
    assert queued["render"] == []


def test_operator_cannot_correct(client, db, operator, job, queued):
    assert log_in(client, "operator").status_code == 200
    track = _track(db)

    assert (
        client.patch(f"/api/jobs/{job.id}/tracks/{track.id}", json={"enabled": False}).status_code
        == 403
    )
    assert (
        client.post(
            f"/api/jobs/{job.id}/tracks", json={"frame": 0, "x": 1, "y": 1, "w": 9, "h": 9}
        ).status_code
        == 403
    )
    segment = db.scalars(select(SpeechSegment)).one()
    url = f"/api/jobs/{job.id}/segments/{segment.id}/words/0"
    assert client.patch(url, json={"redacted": True}).status_code == 403


def test_correction_after_approval_is_409(db, editor, job, queued):
    assert editor.post(f"/api/jobs/{job.id}/approve").status_code == 200
    track = _track(db)

    response = editor.patch(f"/api/jobs/{job.id}/tracks/{track.id}", json={"enabled": False})

    assert response.status_code == 409
    assert response.json()["detail"] == "Zadanie nie jest już w przeglądzie"


def test_unknown_track_is_404(db, editor, job, queued):
    assert (
        editor.patch(f"/api/jobs/{job.id}/tracks/999999", json={"enabled": False}).status_code
        == 404
    )


def test_disabling_clears_needs_review(db, editor, job, queued):
    track = _track(db)
    track.needs_review = True
    db.commit()

    body = editor.patch(f"/api/jobs/{job.id}/tracks/{track.id}", json={"enabled": False}).json()

    assert body["needs_review"] is False


def test_trim_range_drops_boxes(db, editor, job, queued):
    track = _track(db)

    body = editor.patch(
        f"/api/jobs/{job.id}/tracks/{track.id}", json={"first_frame": 5, "last_frame": 9}
    ).json()

    assert (body["first_frame"], body["last_frame"], body["tracking"]) == (5, 9, None)
    db.expire_all()
    boxes = analysis_store.track_boxes(get_vault(db), db.get(Track, track.id))
    assert [b.frame for b in boxes] == list(range(5, 10))
    assert queued["track"] == []


def test_extend_range_requests_tracking(db, editor, job, queued):
    track = _track(db)
    editor.patch(f"/api/jobs/{job.id}/tracks/{track.id}", json={"first_frame": 5, "last_frame": 9})

    body = editor.patch(
        f"/api/jobs/{job.id}/tracks/{track.id}", json={"first_frame": 2, "last_frame": 20}
    ).json()

    assert body["tracking"] == "w_toku"
    db.expire_all()
    row = db.get(Track, track.id)
    assert (row.tracking_first, row.tracking_last, row.tracking_hold) == (2, 20, True)
    assert queued["track"][-1][:2] == (job.id, track.id)


@pytest.mark.parametrize(
    "change", [{"first_frame": -1}, {"last_frame": 25}, {"first_frame": 9, "last_frame": 3}]
)
def test_range_out_of_bounds_is_422(db, editor, job, queued, change):
    track = _track(db)

    response = editor.patch(f"/api/jobs/{job.id}/tracks/{track.id}", json=change)

    assert response.status_code == 422


@pytest.mark.parametrize(
    "box",
    [
        {"frame": 0, "x": 1270, "y": 0, "w": 20, "h": 20},
        {"frame": 0, "x": 0, "y": 0, "w": 3, "h": 20},
        {"frame": 25, "x": 0, "y": 0, "w": 20, "h": 20},
        {"frame": 0, "x": 0, "y": 0, "w": 20, "h": 20, "last_frame": 25},
    ],
)
def test_manual_box_validated(db, editor, job, queued, box):
    assert editor.post(f"/api/jobs/{job.id}/tracks", json=box).status_code == 422


def test_delete_manual_track(db, editor, job, queued):
    manual = editor.post(
        f"/api/jobs/{job.id}/tracks", json={"frame": 0, "x": 10, "y": 10, "w": 20, "h": 20}
    ).json()

    assert editor.delete(f"/api/jobs/{job.id}/tracks/{manual['id']}").status_code == 204
    assert db.get(Track, manual["id"]) is None


def test_delete_auto_track_is_409(db, editor, job, queued):
    track = _track(db)

    assert editor.delete(f"/api/jobs/{job.id}/tracks/{track.id}").status_code == 409


def test_word_toggle_sets_edited(db, editor, job, queued):
    segment = db.scalars(select(SpeechSegment)).one()
    url = f"/api/jobs/{job.id}/segments/{segment.id}/words"

    cut = editor.patch(f"{url}/0", json={"redacted": True})
    restored = editor.patch(f"{url}/1", json={"redacted": False})

    assert cut.status_code == restored.status_code == 200
    assert cut.json()["redacted"] is True and cut.json()["edited"] is True
    db.expire_all()
    words = analysis_store.segment_words(get_vault(db), db.get(SpeechSegment, segment.id))
    assert [(w.redacted, w.edited, w.is_pii) for w in words] == [
        (True, True, False),
        (False, True, True),
    ]
    assert editor.patch(f"{url}/2", json={"redacted": True}).status_code == 404


def test_corrections_counted_and_audited_without_text(db, editor, job, queued):
    track = _track(db)
    segment = db.scalars(select(SpeechSegment)).one()

    editor.patch(f"/api/jobs/{job.id}/tracks/{track.id}", json={"enabled": False})
    editor.patch(f"/api/jobs/{job.id}/segments/{segment.id}/words/1", json={"redacted": False})

    db.expire_all()
    stored = db.get(Job, job.id)
    assert stored.corrections == 2
    assert stored.preview_version == 2
    assert editor.get(f"/api/jobs/{job.id}/review").json()["corrections"] == 2
    assert [args[1] for args in queued["preview"]] == [1, 2]
    entries = _audit(db)
    assert [e.details["kind"] for e in entries] == ["track_disabled", "word_restored"]
    assert entries[0].details["category"] == "twarz"
    assert all("Nowak" not in str(e.details) for e in entries)


def test_approve_blocked_while_tracking(db, editor, job, queued):
    editor.post(f"/api/jobs/{job.id}/tracks", json={"frame": 0, "x": 10, "y": 10, "w": 20, "h": 20})

    response = editor.post(f"/api/jobs/{job.id}/approve")

    assert response.status_code == 409
    assert response.json()["detail"] == "Poczekaj na zakończenie śledzenia ręcznych masek"
    assert queued["render"] == []
    _finish_tracking(db)
    assert editor.post(f"/api/jobs/{job.id}/approve").status_code == 200
