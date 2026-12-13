"""Odczyt wyników analizy w widoku przeglądu (M6, Task 6)."""

import io
import json

import pytest
from sqlalchemy import select

from app import analysis_store
from app.models import AuditLog, Job, JobStatus, Role
from app.vault.service import get_vault
from tests.factories import log_in, make_job, make_user
from velum_engine.contract import (
    AnalysisResult,
    Box,
    SpeechSegment,
    Track,
    TrackCategory,
    Word,
)
from velum_engine.media import probe
from velum_engine.testing import make_media

SOURCE = "wywiad_Jan_Kowalski.mp4"


@pytest.fixture
def operator(db):
    return make_user(db, login="operator", role=Role.OPERATOR)


@pytest.fixture
def redaktor(db):
    return make_user(db, login="redaktor", role=Role.REDAKTOR)


def analysis() -> AnalysisResult:
    return AnalysisResult(
        tracks=[
            Track(
                category=TrackCategory.TWARZ,
                boxes=[Box(0, 10, 20, 30, 40), Box(1, 12, 20, 30, 40)],
                confidence=0.91,
            ),
            Track(
                category=TrackCategory.TEKST,
                boxes=[Box(3, 100, 50, 200, 30)],
                confidence=0.4,
                needs_review=True,
            ),
        ],
        segments=[
            SpeechSegment(
                speaker="S1",
                is_reporter=False,
                start_ms=1000,
                end_ms=3000,
                words=[
                    Word("Nazywam", 1000, 1400),
                    Word("Kowalski", 1500, 2000, is_pii=True, pii_type="nazwisko", redacted=True),
                ],
            )
        ],
    )


def reviewable(db, owner, status=JobStatus.DO_PRZEGLADU, result=None) -> Job:
    buf = io.BytesIO()
    make_media(buf)
    buf.seek(0)
    info = probe(buf)
    job = make_job(db, owner=owner, status=status, attempt=1, media=info.to_json(), source=SOURCE)
    vault = get_vault(db)
    vault.create(job)
    vault.write_original(job.id, buf)
    analysis_store.save_result(db, vault, job.id, result or analysis())
    db.commit()
    return job


def test_analysis_returns_tracks_and_segments(client, db, operator, redaktor):
    job = reviewable(db, operator)
    assert log_in(client, "redaktor").status_code == 200

    response = client.get(f"/api/jobs/{job.id}/analysis")

    assert response.status_code == 200
    body = response.json()
    assert body["media"]["frame_count"] == 25
    assert body["media"]["width"] == 1280
    face, text = body["tracks"]
    assert face["category"] == "twarz"
    assert face["frames"] == [[0, 10, 20, 30, 40], [1, 12, 20, 30, 40]]
    assert face["enabled"] is True and face["source"] == "auto"
    assert text["needs_review"] is True
    assert isinstance(face["id"], int)
    [segment] = body["segments"]
    assert segment["speaker"] == "S1"
    assert segment["words"][1] == {
        "text": "Kowalski",
        "start_ms": 1500,
        "end_ms": 2000,
        "is_pii": True,
        "pii_type": "nazwisko",
        "redacted": True,
    }


def test_operator_sees_only_own_jobs(client, db, operator, redaktor):
    other = make_user(db, login="operator2", role=Role.OPERATOR)
    job = reviewable(db, other)
    assert log_in(client, "operator").status_code == 200

    assert client.get(f"/api/jobs/{job.id}/analysis").status_code == 404

    own = reviewable(db, operator)
    assert client.get(f"/api/jobs/{own.id}/analysis").status_code == 200


@pytest.mark.parametrize("role", [Role.ADMIN, Role.IOD])
def test_admin_and_iod_cannot_read_analysis(client, db, operator, role):
    make_user(db, login="inny", role=role)
    job = reviewable(db, operator)
    assert log_in(client, "inny").status_code == 200

    assert client.get(f"/api/jobs/{job.id}/analysis").status_code == 403


@pytest.mark.parametrize("status", [JobStatus.ANALIZA, JobStatus.ZATWIERDZONE, JobStatus.GOTOWE])
def test_analysis_only_while_waiting_for_review(client, db, operator, redaktor, status):
    job = reviewable(db, operator, status=status)
    assert log_in(client, "redaktor").status_code == 200

    response = client.get(f"/api/jobs/{job.id}/analysis")

    assert response.status_code == 409
    assert response.json()["detail"] == "Zadanie nie czeka na przegląd"


def test_shredded_job_gives_404(client, db, operator, redaktor):
    job = reviewable(db, operator)
    get_vault(db).shred(job.id)
    db.commit()
    assert log_in(client, "redaktor").status_code == 200

    assert client.get(f"/api/jobs/{job.id}/analysis").status_code == 404


def test_reading_analysis_is_audited_without_content(client, db, operator, redaktor):
    job = reviewable(db, operator)
    assert log_in(client, "redaktor").status_code == 200

    client.get(f"/api/jobs/{job.id}/analysis")

    [entry] = db.scalars(select(AuditLog).where(AuditLog.action == "review.analysis_viewed")).all()
    assert entry.object_id == str(job.id)
    assert entry.user_id == redaktor.id
    dumped = json.dumps(entry.details)
    assert "Kowalski" not in dumped


def test_response_size_for_long_material(client, db, operator, redaktor):
    """Ryzyko 3: 30 min, 25 kl./s, 20 ścieżek obecnych przez całe nagranie."""
    frames = 30 * 60 * 25
    tracks = [
        Track(
            category=TrackCategory.TWARZ,
            boxes=[Box(f, 100 + i, 200, 64, 80) for f in range(frames)],
            confidence=0.9,
        )
        for i in range(20)
    ]
    job = reviewable(db, operator, result=AnalysisResult(tracks=tracks))
    assert log_in(client, "redaktor").status_code == 200

    response = client.get(f"/api/jobs/{job.id}/analysis")

    assert response.status_code == 200
    size_mb = len(response.content) / 1e6
    print(f"rozmiar odpowiedzi: {size_mb:.1f} MB")
    assert size_mb < 30
