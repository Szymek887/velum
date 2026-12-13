"""Korekty redaktora w przeglądzie (M6, Task 8): maski, ręczne ścieżki, słowa i mówcy."""

import io

import av
import numpy as np
import pytest
from sqlalchemy import select

from app import analysis_store, processing
from app.api.jobs import get_render_enqueue
from app.config import get_settings
from app.models import AuditLog, Job, JobStatus, ResultFile, Role, Track
from app.vault.service import get_vault
from tests.factories import log_in, make_job, make_user
from velum_engine.contract import (
    AnalysisResult,
    Box,
    SpeechSegment,
    TrackCategory,
    Word,
)
from velum_engine.contract import Track as TrackResult
from velum_engine.media import probe
from velum_engine.testing import make_media

FRAMES = 25
_RNG = np.random.default_rng(7)
_NOISE = _RNG.integers(0, 256, (720, 1280, 3), dtype=np.uint8)


def noise(_index: int) -> np.ndarray:
    """Szum w całym kadrze: obszar niezamaskowany ma dużą zmienność, zamaskowany zerową."""
    return _NOISE


@pytest.fixture
def operator(db):
    return make_user(db, login="operator", role=Role.OPERATOR)


@pytest.fixture
def redaktor(db):
    return make_user(db, login="redaktor", role=Role.REDAKTOR)


@pytest.fixture
def no_enqueue(client):
    client.app.dependency_overrides[get_render_enqueue] = lambda: lambda job_id, attempt: None


def reviewable(db, owner, status=JobStatus.DO_PRZEGLADU) -> Job:
    buf = io.BytesIO()
    make_media(buf, frames=FRAMES, pattern=noise)
    buf.seek(0)
    info = probe(buf)
    buf.seek(0)
    job = make_job(
        db,
        owner=owner,
        status=status,
        attempt=1,
        media=info.to_json(),
        source="wywiad.mp4",
        container=info.container,
        video_codec=info.video_codec,
        width=info.width,
        height=info.height,
    )
    vault = get_vault(db)
    vault.create(job)
    vault.write_original(job.id, buf)
    analysis_store.save_result(
        db,
        vault,
        job.id,
        AnalysisResult(
            tracks=[
                TrackResult(
                    TrackCategory.TWARZ, [Box(f, 100, 100, 200, 200) for f in range(FRAMES)], 0.9
                )
            ],
            segments=[
                SpeechSegment(
                    speaker="S1",
                    is_reporter=False,
                    start_ms=0,
                    end_ms=900,
                    words=[
                        Word("Nazywam", 0, 300),
                        Word("Kowalski", 300, 900, is_pii=True, pii_type="nazwisko", redacted=True),
                    ],
                )
            ],
        ),
    )
    db.commit()
    return job


def ids(db, job):
    track = db.scalars(select(Track).where(Track.job_id == job.id)).one()
    segment = analysis_store.segment_rows(db, job.id)[0]
    return track.id, segment.id


def actions(db, name):
    return list(db.scalars(select(AuditLog).where(AuditLog.action == name)))


def test_disable_and_enable_track(client, db, operator, redaktor):
    job = reviewable(db, operator)
    track_id, _ = ids(db, job)
    assert log_in(client, "redaktor").status_code == 200

    response = client.patch(f"/api/jobs/{job.id}/tracks/{track_id}", json={"enabled": False})

    assert response.status_code == 200
    assert response.json()["enabled"] is False
    assert response.json()["frames"][0] == [0, 100, 100, 200, 200]
    db.expire_all()
    assert db.get(Track, track_id).enabled is False
    [entry] = actions(db, "review.track_updated")
    assert entry.details == {"track_id": track_id, "enabled": False}


def test_add_manual_track_interpolates_between_keyframes(client, db, operator, redaktor):
    job = reviewable(db, operator)
    assert log_in(client, "redaktor").status_code == 200

    response = client.post(
        f"/api/jobs/{job.id}/tracks",
        json={
            "start_frame": 2,
            "end_frame": 6,
            "box": {"x": 100, "y": 100, "w": 40, "h": 40},
            "end_box": {"x": 140, "y": 60, "w": 80, "h": 40},
        },
    )

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["category"] == "recznie"
    assert body["source"] == "redaktor"
    assert body["frames"] == [
        [2, 100, 100, 40, 40],
        [3, 110, 90, 50, 40],
        [4, 120, 80, 60, 40],
        [5, 130, 70, 70, 40],
        [6, 140, 60, 80, 40],
    ]
    [entry] = actions(db, "review.track_added")
    assert entry.details == {"track_id": body["id"], "frames": 5}


def test_static_manual_track(client, db, operator, redaktor):
    job = reviewable(db, operator)
    assert log_in(client, "redaktor").status_code == 200

    response = client.post(
        f"/api/jobs/{job.id}/tracks",
        json={"start_frame": 0, "end_frame": 1, "box": {"x": 0, "y": 0, "w": 10, "h": 10}},
    )

    assert response.json()["frames"] == [[0, 0, 0, 10, 10], [1, 0, 0, 10, 10]]


@pytest.mark.parametrize(
    "payload",
    [
        {"start_frame": 5, "end_frame": 2, "box": {"x": 0, "y": 0, "w": 10, "h": 10}},
        {"start_frame": 0, "end_frame": FRAMES, "box": {"x": 0, "y": 0, "w": 10, "h": 10}},
        {"start_frame": 0, "end_frame": 1, "box": {"x": 1275, "y": 0, "w": 10, "h": 10}},
        {"start_frame": 0, "end_frame": 1, "box": {"x": 0, "y": 0, "w": 1, "h": 10}},
        {"start_frame": 0, "end_frame": 1, "box": {"x": -1, "y": 0, "w": 10, "h": 10}},
        {
            "start_frame": 0,
            "end_frame": 1,
            "box": {"x": 0, "y": 0, "w": 10, "h": 10},
            "end_box": {"x": 0, "y": 715, "w": 10, "h": 10},
        },
    ],
)
def test_manual_track_must_fit_the_frame(client, db, operator, redaktor, payload):
    job = reviewable(db, operator)
    assert log_in(client, "redaktor").status_code == 200

    response = client.post(f"/api/jobs/{job.id}/tracks", json=payload)

    assert response.status_code == 422


def test_only_manual_tracks_can_be_deleted(client, db, operator, redaktor):
    job = reviewable(db, operator)
    track_id, _ = ids(db, job)
    assert log_in(client, "redaktor").status_code == 200
    manual = client.post(
        f"/api/jobs/{job.id}/tracks",
        json={"start_frame": 0, "end_frame": 0, "box": {"x": 0, "y": 0, "w": 10, "h": 10}},
    ).json()

    auto = client.delete(f"/api/jobs/{job.id}/tracks/{track_id}")
    removed = client.delete(f"/api/jobs/{job.id}/tracks/{manual['id']}")

    assert auto.status_code == 409
    assert auto.json()["detail"] == "Usunąć można tylko maskę dodaną ręcznie; wykrytą wyłącz"
    assert removed.status_code == 204
    assert db.get(Track, manual["id"]) is None
    assert len(actions(db, "review.track_deleted")) == 1


def test_restore_and_cut_word(client, db, operator, redaktor):
    job = reviewable(db, operator)
    _, segment_id = ids(db, job)
    assert log_in(client, "redaktor").status_code == 200

    response = client.patch(
        f"/api/jobs/{job.id}/segments/{segment_id}/words/1", json={"redacted": False}
    )

    assert response.status_code == 200
    assert response.json()["words"][1]["redacted"] is False
    db.expire_all()
    [segment] = analysis_store.load_segments(db, get_vault(db), job.id)
    assert segment.words[1].redacted is False
    [entry] = actions(db, "review.segment_updated")
    assert entry.details == {"segment_id": segment_id, "word": 1, "redacted": False}
    assert "Kowalski" not in str(entry.details)
    missing = client.patch(
        f"/api/jobs/{job.id}/segments/{segment_id}/words/5", json={"redacted": True}
    )
    assert missing.status_code == 404


def test_choose_speaker(client, db, operator, redaktor):
    job = reviewable(db, operator)
    _, segment_id = ids(db, job)
    assert log_in(client, "redaktor").status_code == 200

    response = client.patch(f"/api/jobs/{job.id}/segments/{segment_id}", json={"is_reporter": True})

    assert response.status_code == 200
    assert response.json()["is_reporter"] is True
    [entry] = actions(db, "review.segment_updated")
    assert entry.details == {"segment_id": segment_id, "is_reporter": True}


def test_operator_cannot_correct(client, db, operator, redaktor):
    job = reviewable(db, operator)
    track_id, segment_id = ids(db, job)
    assert log_in(client, "operator").status_code == 200
    base = f"/api/jobs/{job.id}"

    assert client.patch(f"{base}/tracks/{track_id}", json={"enabled": False}).status_code == 403
    box = {"x": 0, "y": 0, "w": 10, "h": 10}
    manual = {"start_frame": 0, "end_frame": 0, "box": box}
    assert client.post(f"{base}/tracks", json=manual).status_code == 403
    assert client.delete(f"{base}/tracks/{track_id}").status_code == 403
    word = f"{base}/segments/{segment_id}/words/0"
    assert client.patch(word, json={"redacted": True}).status_code == 403
    speaker = f"{base}/segments/{segment_id}"
    assert client.patch(speaker, json={"is_reporter": True}).status_code == 403


def test_corrections_only_in_review(client, db, operator, redaktor):
    job = reviewable(db, operator, status=JobStatus.ZATWIERDZONE)
    track_id, _ = ids(db, job)
    assert log_in(client, "redaktor").status_code == 200

    response = client.patch(f"/api/jobs/{job.id}/tracks/{track_id}", json={"enabled": False})

    assert response.status_code == 409


def test_objects_of_another_job_are_not_found(client, db, operator, redaktor):
    job = reviewable(db, operator)
    other = reviewable(db, operator)
    track_id, segment_id = ids(db, other)
    assert log_in(client, "redaktor").status_code == 200

    track = client.patch(f"/api/jobs/{job.id}/tracks/{track_id}", json={"enabled": False})
    segment = client.patch(f"/api/jobs/{job.id}/segments/{segment_id}", json={"is_reporter": True})

    assert track.status_code == 404
    assert segment.status_code == 404


def _region(frame: np.ndarray, x: int, y: int, w: int, h: int) -> np.ndarray:
    # Środek obszaru: krawędzie maski rozmywa podpróbkowanie chrominancji i kompresja.
    return frame[y + 20 : y + h - 20, x + 20 : x + w - 20]


def test_render_uses_corrections(client, db, operator, redaktor, no_enqueue):
    """Wyłączona maska nie zasłania obrazu, a ręczna zasłania (render po zatwierdzeniu).

    Tylko kategoria Twarze: test dotyczy obrazu, a mowa osoby postronnej wymagałaby modelu
    zmiany głosu (M5), którego nie ma w środowisku testów."""
    job = reviewable(db, operator)
    job.categories = ["twarze"]
    db.commit()
    track_id, _ = ids(db, job)
    assert log_in(client, "redaktor").status_code == 200
    base = f"/api/jobs/{job.id}"
    client.patch(f"{base}/tracks/{track_id}", json={"enabled": False})
    manual = {
        "start_frame": 0,
        "end_frame": FRAMES - 1,
        "box": {"x": 700, "y": 300, "w": 200, "h": 200},
    }
    assert client.post(f"{base}/tracks", json=manual).status_code == 201
    assert client.post(f"{base}/approve").status_code == 200

    db.expire_all()
    processing.run_render(db, get_vault(db), job.id, db.get(Job, job.id).attempt)

    db.expire_all()
    assert db.get(Job, job.id).status == JobStatus.GOTOWE
    result = get_settings().data_dir / db.get(ResultFile, job.id).path
    with av.open(str(result)) as container:
        frame = next(container.decode(video=0)).to_ndarray(format="gray")
    assert _region(frame, 700, 300, 200, 200).std() < 2
    assert _region(frame, 100, 100, 200, 200).std() > 10
