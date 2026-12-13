"""Odtwarzanie oryginału w przeglądzie z obsługą ``Range`` (M6, Task 7)."""

import io
from pathlib import Path

import pytest
from sqlalchemy import select

from app.config import get_settings
from app.models import AuditLog, JobStatus, Role
from app.vault.service import get_vault
from tests.factories import log_in, make_job, make_user
from velum_engine.media import probe
from velum_engine.testing import make_media


@pytest.fixture
def operator(db):
    return make_user(db, login="operator", role=Role.OPERATOR)


@pytest.fixture
def redaktor(db):
    return make_user(db, login="redaktor", role=Role.REDAKTOR)


def stored(db, owner, fmt="mp4", status=JobStatus.DO_PRZEGLADU):
    buf = io.BytesIO()
    if fmt == "mp3":
        make_media(buf, fmt="mp3", video=None, audio="libmp3lame")
    else:
        make_media(buf, fmt=fmt)
    data = buf.getvalue()
    buf.seek(0)
    info = probe(buf)
    buf.seek(0)
    job = make_job(
        db,
        owner=owner,
        status=status,
        attempt=1,
        media=info.to_json(),
        source=f"a.{fmt}",
        container=info.container,
        video_codec=info.video_codec,
        audio_codec=info.audio_codec,
    )
    vault = get_vault(db)
    vault.create(job)
    vault.write_original(job.id, buf)
    db.commit()
    return job, data


def _views(db) -> list[AuditLog]:
    query = select(AuditLog).where(AuditLog.action == "review.original_viewed")
    return list(db.scalars(query))


def test_full_original_without_range(client, db, operator, redaktor):
    job, data = stored(db, operator)
    assert log_in(client, "redaktor").status_code == 200

    response = client.get(f"/api/jobs/{job.id}/original")

    assert response.status_code == 200
    assert response.content == data
    assert response.headers["content-type"] == "video/mp4"
    assert response.headers["accept-ranges"] == "bytes"
    assert response.headers["content-length"] == str(len(data))
    assert response.headers["cache-control"] == "no-store"


@pytest.mark.parametrize(
    ("header", "start", "end"),
    [("bytes=0-99", 0, 99), ("bytes=100-", 100, None), ("bytes=-50", None, None)],
)
def test_range_requests(client, db, operator, redaktor, header, start, end):
    job, data = stored(db, operator)
    assert log_in(client, "redaktor").status_code == 200

    response = client.get(f"/api/jobs/{job.id}/original", headers={"Range": header})

    size = len(data)
    if start is None:
        start, end = size - 50, size - 1
    elif end is None:
        end = size - 1
    assert response.status_code == 206
    assert response.content == data[start : end + 1]
    assert response.headers["content-range"] == f"bytes {start}-{end}/{size}"
    assert response.headers["content-length"] == str(end - start + 1)


def test_range_across_vault_chunks(client, db, operator, redaktor):
    """Zakres przechodzący przez granicę porcji sejfu (1 MiB) wymaga dwóch porcji."""
    job, data = stored(db, operator)
    if len(data) < 2:
        pytest.skip("materiał za mały")
    assert log_in(client, "redaktor").status_code == 200
    middle = len(data) // 2

    response = client.get(
        f"/api/jobs/{job.id}/original", headers={"Range": f"bytes={middle - 10}-{middle + 10}"}
    )

    assert response.content == data[middle - 10 : middle + 11]


@pytest.mark.parametrize("header", ["bytes=999999999-", "bytes=5-2", "bytes=-0"])
def test_unsatisfiable_range(client, db, operator, redaktor, header):
    job, data = stored(db, operator)
    assert log_in(client, "redaktor").status_code == 200

    response = client.get(f"/api/jobs/{job.id}/original", headers={"Range": header})

    assert response.status_code == 416
    assert response.headers["content-range"] == f"bytes */{len(data)}"


def test_multiple_ranges_fall_back_to_full_content(client, db, operator, redaktor):
    job, data = stored(db, operator)
    assert log_in(client, "redaktor").status_code == 200

    response = client.get(f"/api/jobs/{job.id}/original", headers={"Range": "bytes=0-1,5-6"})

    assert response.status_code == 200
    assert response.content == data


def test_content_type_for_mov_and_mp3(client, db, operator, redaktor):
    mov, _ = stored(db, operator, fmt="mov")
    mp3, _ = stored(db, operator, fmt="mp3")
    assert log_in(client, "redaktor").status_code == 200

    assert client.get(f"/api/jobs/{mov.id}/original").headers["content-type"] == "video/quicktime"
    assert client.get(f"/api/jobs/{mp3.id}/original").headers["content-type"] == "audio/mpeg"


def test_permissions_and_state(client, db, operator, redaktor):
    other = make_user(db, login="operator2", role=Role.OPERATOR)
    foreign, _ = stored(db, other)
    done, _ = stored(db, operator, status=JobStatus.GOTOWE)
    make_user(db, login="admin", role=Role.ADMIN)

    assert log_in(client, "operator").status_code == 200
    assert client.get(f"/api/jobs/{foreign.id}/original").status_code == 404
    assert client.get(f"/api/jobs/{done.id}/original").status_code == 409
    client.post("/api/auth/logout")
    assert log_in(client, "admin").status_code == 200
    assert client.get(f"/api/jobs/{foreign.id}/original").status_code == 403


def test_audited_once_per_playback_start(client, db, operator, redaktor):
    job, data = stored(db, operator)
    assert log_in(client, "redaktor").status_code == 200
    url = f"/api/jobs/{job.id}/original"

    client.get(url, headers={"Range": "bytes=0-"})
    client.get(url, headers={"Range": "bytes=100-200"})
    client.get(url, headers={"Range": "bytes=300-"})

    [entry] = _views(db)
    assert entry.object_id == str(job.id)
    assert entry.details == {}


def test_nothing_written_in_plain_text(client, db, operator, redaktor):
    """Odczyt odszyfrowuje porcje w pamięci: w katalogu danych nie ma jawnej treści."""
    job, data = stored(db, operator)
    assert log_in(client, "redaktor").status_code == 200
    marker = data[len(data) // 2 : len(data) // 2 + 64]

    client.get(f"/api/jobs/{job.id}/original")

    root = Path(get_settings().data_dir)
    for path in root.rglob("*"):
        parts = path.relative_to(root).parts
        # Wyniki innych zadań (np. z testów renderu) są z założenia jawne, a syntetyczny
        # materiał jest deterministyczny, więc mogą zawierać te same bajty.
        if parts[0] == "results" and str(job.id) not in parts:
            continue
        if path.is_file():
            assert marker not in path.read_bytes(), path
