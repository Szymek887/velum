"""Odtwarzanie podglądów z sejfu z obsługą Range (WF-24, NF-18) i czasy klatek."""

import pytest
from sqlalchemy import select, update

from app import previews
from app.api.review import get_preview_enqueue
from app.models import AuditLog, Job, JobStatus, Role
from app.ranges import RangeNotSatisfiable, parse_range
from app.vault.service import get_vault
from tests.factories import log_in, make_user
from tests.test_review_read_api import reviewable


@pytest.mark.parametrize(
    ("header", "expected"),
    [
        (None, None),
        ("bytes=0-", (0, 999)),
        ("bytes=100-199", (100, 199)),
        ("bytes=900-5000", (900, 999)),
        ("bytes=-500", (500, 999)),
        ("bytes=-5000", (0, 999)),
    ],
)
def test_range_parsing(header, expected):
    assert parse_range(header, 1000) == expected


@pytest.mark.parametrize(
    "header", ["bytes=0-1,5-9", "bytes=1000-", "bytes=5-2", "items=0-1", "bytes=-"]
)
def test_range_not_satisfiable(header):
    with pytest.raises(RangeNotSatisfiable):
        parse_range(header, 1000)


@pytest.fixture
def operator(db):
    return make_user(db, login="operator", role=Role.OPERATOR)


@pytest.fixture
def redaktor(db):
    return make_user(db, login="redaktor", role=Role.REDAKTOR)


@pytest.fixture
def job(db, operator):
    job = reviewable(db, operator)
    previews.run_preview(db, get_vault(db), job.id, 0)
    db.expire_all()
    return db.get(Job, job.id)


def _plain(db, name: str, job) -> bytes:
    reader = get_vault(db).blob_reader(job.id, name)
    try:
        return reader.read()
    finally:
        reader.close()


def test_preview_streams_whole_file(client, db, redaktor, job):
    assert log_in(client, "redaktor").status_code == 200

    response = client.get(f"/api/jobs/{job.id}/preview/original")

    assert response.status_code == 200
    assert response.headers["content-type"] == "video/mp4"
    assert response.headers["accept-ranges"] == "bytes"
    assert "no-store" in response.headers["cache-control"]
    assert response.content == _plain(db, previews.ORIGINAL, job)


def test_preview_streams_partial_content(client, db, redaktor, job):
    assert log_in(client, "redaktor").status_code == 200
    plain = _plain(db, previews.result_name(0), job)

    response = client.get(
        f"/api/jobs/{job.id}/preview/result?v=0", headers={"Range": "bytes=10-109"}
    )

    assert response.status_code == 206
    assert response.headers["content-range"] == f"bytes 10-109/{len(plain)}"
    assert response.content == plain[10:110]


def test_preview_bad_range_is_416(client, db, redaktor, job):
    assert log_in(client, "redaktor").status_code == 200

    response = client.get(
        f"/api/jobs/{job.id}/preview/original", headers={"Range": "bytes=0-1,4-5"}
    )

    assert response.status_code == 416
    assert response.headers["content-range"].startswith("bytes */")


def test_preview_result_stale_version_404(client, db, redaktor, job):
    db.execute(update(Job).where(Job.id == job.id).values(preview_version=1))
    db.commit()
    assert log_in(client, "redaktor").status_code == 200

    assert client.get(f"/api/jobs/{job.id}/preview/result?v=1").status_code == 404
    assert client.get(f"/api/jobs/{job.id}/preview/result?v=0").status_code == 200


def test_preview_not_ready_404(client, db, operator, redaktor):
    fresh = reviewable(db, operator)
    assert log_in(client, "redaktor").status_code == 200

    assert client.get(f"/api/jobs/{fresh.id}/preview/original").status_code == 404
    assert client.get(f"/api/jobs/{fresh.id}/frames").status_code == 404


def test_preview_access_like_review(client, db, redaktor, job):
    make_user(db, login="admin", role=Role.ADMIN)
    assert log_in(client, "admin").status_code == 200

    assert client.get(f"/api/jobs/{job.id}/preview/original").status_code == 403


def test_preview_not_audited(client, db, redaktor, job):
    assert log_in(client, "redaktor").status_code == 200
    before = len(list(db.scalars(select(AuditLog))))

    client.get(f"/api/jobs/{job.id}/preview/original", headers={"Range": "bytes=0-99"})
    client.get(f"/api/jobs/{job.id}/preview/original", headers={"Range": "bytes=100-199"})

    assert len(list(db.scalars(select(AuditLog)))) == before


def test_frame_times(client, db, redaktor, job):
    assert log_in(client, "redaktor").status_code == 200

    times = client.get(f"/api/jobs/{job.id}/frames").json()

    assert len(times) == job.media["frame_count"]
    assert times[:3] == [0, 40, 80]


def test_request_preview_again(client, db, redaktor, job):
    calls = []
    client.app.dependency_overrides[get_preview_enqueue] = lambda: lambda *a: calls.append(a)
    job.preview_error = previews.FAILED
    db.commit()
    assert log_in(client, "redaktor").status_code == 200

    response = client.post(f"/api/jobs/{job.id}/preview")

    assert response.status_code == 202
    assert response.json()["error"] is None
    assert calls == [(job.id, 0)]


def test_request_preview_after_approval_409(client, db, redaktor, job):
    db.execute(update(Job).where(Job.id == job.id).values(status=JobStatus.ZATWIERDZONE))
    db.commit()
    assert log_in(client, "redaktor").status_code == 200

    assert client.post(f"/api/jobs/{job.id}/preview").status_code == 409
