"""Odczyt widoku przeglądu (WF-24, T-25) i okna ramek masek."""

import io
from datetime import timedelta

import pytest
from sqlalchemy import select

from app import analysis_store
from app.models import AuditLog, Job, JobStatus, Role, Track
from app.vault.service import get_vault
from tests.factories import log_in, make_job, make_user
from velum_engine.contract import AnalysisResult, Box, Language, TrackCategory, Word
from velum_engine.contract import SpeechSegment as Segment
from velum_engine.contract import Track as TrackResult
from velum_engine.media import probe
from velum_engine.testing import make_media


@pytest.fixture
def operator(db):
    return make_user(db, login="operator", role=Role.OPERATOR)


@pytest.fixture
def redaktor(db):
    return make_user(db, login="redaktor", role=Role.REDAKTOR)


def _result() -> AnalysisResult:
    return AnalysisResult(
        tracks=[
            TrackResult(TrackCategory.TWARZ, [Box(5, 10, 10, 20, 20), Box(6, 11, 10, 20, 20)], 0.9),
            TrackResult(TrackCategory.TABLICA, [Box(1, 40, 40, 30, 10)], 0.4, needs_review=True),
            TrackResult(
                TrackCategory.TWARZ,
                [Box(0, 60, 10, 20, 20)],
                0.8,
                is_reporter=True,
                enabled=False,
            ),
        ],
        segments=[
            Segment(
                "SPEAKER_00",
                False,
                0,
                900,
                [Word("Jan", 0, 400), Word("Nowak", 400, 900, True, "nazwisko", True)],
                language=Language.PL,
            )
        ],
    )


def reviewable(db, owner, *, status=JobStatus.DO_PRZEGLADU, result=None) -> Job:
    buf = io.BytesIO()
    make_media(buf)
    buf.seek(0)
    info = probe(buf)
    job = make_job(
        db,
        owner=owner,
        status=status,
        attempt=1,
        media=info.to_json(),
        source="wywiad_rynek_0312.mp4",
    )
    vault = get_vault(db)
    vault.create(job)
    vault.write_original(job.id, buf)
    analysis_store.save_result(db, vault, job.id, result or _result())
    db.commit()
    return job


def _audit(db, action: str) -> list[AuditLog]:
    return list(db.scalars(select(AuditLog).where(AuditLog.action == action)))


def test_review_lists_tracks_segments_and_media(client, db, operator, redaktor):
    """T-25: jedna odpowiedź zawiera wszystko, czego potrzebuje widok przeglądu."""
    job = reviewable(db, operator)
    assert log_in(client, "redaktor").status_code == 200

    response = client.get(f"/api/jobs/{job.id}/review")

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["job"]["id"] == str(job.id)
    assert body["can_edit"] is True
    media = body["media"]
    assert media["frame_count"] == job.media["frame_count"]
    assert media["fps"] == job.media["fps"]
    assert {"width", "height", "rotation", "duration_ms"} <= media.keys()
    faces = [t for t in body["tracks"] if t["category"] == "twarz"]
    assert {(t["first_frame"], t["last_frame"]) for t in faces} == {(0, 0), (5, 6)}
    plate = next(t for t in body["tracks"] if t["category"] == "tablica")
    assert plate["needs_review"] is True and plate["enabled"] is True
    assert body["segments"][0]["language"] == "pl"
    words = body["segments"][0]["words"]
    assert [w["text"] for w in words] == ["Jan", "Nowak"]
    assert words[1] == {
        "index": 1,
        "text": "Nowak",
        "start_ms": 400,
        "end_ms": 900,
        "is_pii": True,
        "pii_type": "nazwisko",
        "redacted": True,
        "edited": False,
    }
    assert body["preview"] == {
        "original": False,
        "result_version": None,
        "version": 0,
        "audio_processed": True,
        "error": None,
    }


def test_review_labels_are_stable_per_category(client, db, operator, redaktor):
    job = reviewable(db, operator)
    assert log_in(client, "redaktor").status_code == 200

    first = client.get(f"/api/jobs/{job.id}/review").json()["tracks"]
    second = client.get(f"/api/jobs/{job.id}/review").json()["tracks"]

    labels = {(t["category"], t["first_frame"]): t["label"] for t in first}
    assert labels == {("twarz", 0): 1, ("twarz", 5): 2, ("tablica", 1): 1}
    assert [t["id"] for t in first] == [t["id"] for t in second]


def test_review_fills_missing_frame_range(client, db, operator, redaktor):
    """Ścieżki zapisane przed M6 nie mają zakresu: przegląd go wylicza i zapisuje."""
    job = reviewable(db, operator)
    db.execute(Track.__table__.update().values(first_frame=None, last_frame=None))
    db.commit()
    assert log_in(client, "redaktor").status_code == 200

    tracks = client.get(f"/api/jobs/{job.id}/review").json()["tracks"]

    assert {(t["first_frame"], t["last_frame"]) for t in tracks} == {(0, 0), (1, 1), (5, 6)}
    db.expire_all()
    assert all(row.first_frame is not None for row in db.scalars(select(Track)))


def test_operator_sees_only_own_review(client, db, operator, redaktor):
    other = make_user(db, login="operator2", role=Role.OPERATOR)
    own = reviewable(db, operator)
    foreign = reviewable(db, other)
    assert log_in(client, "operator").status_code == 200

    response = client.get(f"/api/jobs/{own.id}/review")
    assert response.status_code == 200
    assert response.json()["can_edit"] is False
    assert client.get(f"/api/jobs/{foreign.id}/review").status_code == 404


@pytest.mark.parametrize("role", [Role.ADMIN, Role.IOD])
def test_admin_and_iod_get_403(client, db, operator, role):
    job = reviewable(db, operator)
    make_user(db, login="inny", role=role)
    assert log_in(client, "inny").status_code == 200

    assert client.get(f"/api/jobs/{job.id}/review").status_code == 403
    assert client.get(f"/api/jobs/{job.id}/boxes?from_frame=0&to_frame=10").status_code == 403


def test_review_not_editable_after_approval(client, db, operator, redaktor):
    job = reviewable(db, operator, status=JobStatus.ZATWIERDZONE)
    assert log_in(client, "redaktor").status_code == 200

    assert client.get(f"/api/jobs/{job.id}/review").json()["can_edit"] is False


@pytest.mark.parametrize("status", [JobStatus.W_KOLEJCE, JobStatus.ANALIZA, JobStatus.BLAD])
def test_review_before_analysis_is_409(client, db, operator, redaktor, status):
    job = reviewable(db, operator, status=status)
    assert log_in(client, "redaktor").status_code == 200

    response = client.get(f"/api/jobs/{job.id}/review")
    assert response.status_code == 409


def test_review_after_shred_is_410(client, db, operator, redaktor):
    job = reviewable(db, operator, status=JobStatus.GOTOWE)
    get_vault(db).shred(job.id)
    analysis_store.purge(db, job.id)
    db.commit()
    assert log_in(client, "redaktor").status_code == 200

    response = client.get(f"/api/jobs/{job.id}/review")
    assert response.status_code == 410
    assert "retencji" in response.json()["detail"]


def test_boxes_window(client, db, operator, redaktor):
    job = reviewable(db, operator)
    assert log_in(client, "redaktor").status_code == 200
    tracks = client.get(f"/api/jobs/{job.id}/review").json()["tracks"]
    face = next(t for t in tracks if t["first_frame"] == 5)

    response = client.get(f"/api/jobs/{job.id}/boxes?from_frame=4&to_frame=5")

    assert response.status_code == 200
    assert response.json() == {"tracks": {str(face["id"]): [[5, 10, 10, 20, 20]]}}


def test_boxes_window_limits(client, db, operator, redaktor):
    job = reviewable(db, operator)
    assert log_in(client, "redaktor").status_code == 200

    assert client.get(f"/api/jobs/{job.id}/boxes?from_frame=0&to_frame=1500").status_code == 422
    assert client.get(f"/api/jobs/{job.id}/boxes?from_frame=10&to_frame=5").status_code == 422
    assert client.get(f"/api/jobs/{job.id}/boxes?from_frame=0&to_frame=1499").status_code == 200


def test_review_opened_audited_once_per_session(client, db, operator, redaktor, frozen_clock):
    job = reviewable(db, operator)
    assert log_in(client, "redaktor").status_code == 200

    client.get(f"/api/jobs/{job.id}/review")
    client.get(f"/api/jobs/{job.id}/review")

    entries = _audit(db, "job.review_opened")
    assert len(entries) == 1
    assert entries[0].object_id == str(job.id)
    assert "wywiad" not in str(entries[0].details)

    client.post("/api/auth/logout")
    frozen_clock.advance(timedelta(seconds=60))  # nowy kod TOTP (ochrona przed powtórzeniem)
    assert log_in(client, "redaktor").status_code == 200
    client.get(f"/api/jobs/{job.id}/review")
    assert len(_audit(db, "job.review_opened")) == 2
