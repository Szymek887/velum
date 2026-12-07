import io

import pytest
from sqlalchemy import select

from app import analysis_store, processing
from app.api.jobs import get_render_enqueue
from app.models import AuditLog, Job, JobStatus, ResultFile, Role
from app.vault.service import get_vault
from tests.factories import log_in, make_job, make_user
from velum_engine.contract import AnalysisResult
from velum_engine.media import probe
from velum_engine.testing import make_media


@pytest.fixture
def rendered(client):
    calls: list = []
    client.app.dependency_overrides[get_render_enqueue] = lambda: (
        lambda job_id, attempt: calls.append((job_id, attempt))
    )
    return calls


@pytest.fixture
def operator(db):
    return make_user(db, login="operator", role=Role.OPERATOR)


@pytest.fixture
def redaktor(db):
    return make_user(db, login="redaktor", role=Role.REDAKTOR)


def _reviewable(db, owner) -> Job:
    buf = io.BytesIO()
    make_media(buf)
    buf.seek(0)
    info = probe(buf)
    job = make_job(
        db,
        owner=owner,
        status=JobStatus.DO_PRZEGLADU,
        attempt=1,
        media=info.to_json(),
        source="wywiad_rynek_0312.mp4",
    )
    vault = get_vault(db)
    vault.create(job)
    vault.write_original(job.id, buf)
    analysis_store.save_result(db, vault, job.id, AnalysisResult())
    db.commit()
    return job


def _audit(db, action: str) -> list[AuditLog]:
    return list(db.scalars(select(AuditLog).where(AuditLog.action == action)))


def test_operator_cannot_approve(client, db, operator, rendered):
    job = _reviewable(db, operator)
    assert log_in(client, "operator").status_code == 200
    assert client.post(f"/api/jobs/{job.id}/approve").status_code == 403
    assert client.post(f"/api/jobs/{job.id}/reject").status_code == 403
    assert rendered == []


def test_export_impossible_before_approval(client, db, operator, rendered):
    job = _reviewable(db, operator)
    assert log_in(client, "operator").status_code == 200
    response = client.get(f"/api/jobs/{job.id}/result")
    assert response.status_code == 404
    assert response.json()["detail"] == "Wynik nie jest gotowy"


def test_approve_enqueues_render_and_starts_retention(client, db, operator, redaktor, rendered):
    job = _reviewable(db, operator)
    assert log_in(client, "redaktor").status_code == 200

    response = client.post(f"/api/jobs/{job.id}/approve")

    assert response.status_code == 200, response.text
    assert response.json()["status"] == "zatwierdzone"
    db.expire_all()
    job = db.get(Job, job.id)
    assert job.expires_at is not None and job.attempt == 2
    # Render zaczyna od pierwszej próby swojego etapu, niezależnie od ponowień analizy.
    assert job.stage_attempt == 1
    assert rendered == [(job.id, 2)]
    assert _audit(db, "job.approved")[0].user_id == redaktor.id


def test_approve_twice_conflict(client, db, operator, redaktor, rendered):
    job = _reviewable(db, operator)
    assert log_in(client, "redaktor").status_code == 200
    assert client.post(f"/api/jobs/{job.id}/approve").status_code == 200

    response = client.post(f"/api/jobs/{job.id}/approve")

    assert response.status_code == 409
    assert response.json()["detail"] == "Niedozwolona zmiana stanu zadania"
    assert len(rendered) == 1


def test_reject_produces_no_result(client, db, operator, redaktor, rendered):
    job = _reviewable(db, operator)
    assert log_in(client, "redaktor").status_code == 200

    response = client.post(f"/api/jobs/{job.id}/reject")

    assert response.status_code == 200
    assert response.json()["status"] == "odrzucone"
    assert rendered == []
    assert len(_audit(db, "job.rejected")) == 1
    assert client.get(f"/api/jobs/{job.id}/result").status_code == 404


def _render(client, db, job):
    assert client.post(f"/api/jobs/{job.id}/approve").status_code == 200
    processing.run_render(db, get_vault(db), job.id, 2)


def test_result_download_name(client, db, operator, redaktor, rendered, frozen_clock):
    job = _reviewable(db, operator)
    assert log_in(client, "redaktor").status_code == 200
    _render(client, db, job)
    assert log_in(client, "operator").status_code == 200

    response = client.get(f"/api/jobs/{job.id}/result")

    assert response.status_code == 200
    assert "wywiad_rynek_0312_anon_20261205.mp4" in response.headers["content-disposition"]
    assert response.content == (get_vault(db).root / db.get(ResultFile, job.id).path).read_bytes()
    downloaded = _audit(db, "result.downloaded")
    assert [(e.object_id, e.user_id) for e in downloaded] == [(str(job.id), operator.id)]
    assert "wywiad" not in str(downloaded[0].details)
    detail = client.get(f"/api/jobs/{job.id}").json()
    assert detail["status"] == "gotowe"
    assert detail["result"]["filename"] == "wywiad_rynek_0312_anon_20261205.mp4"
    # Lista zadań pokazuje ten sam wynik (pliki wynikowe strony pobierane jednym zapytaniem).
    listed = client.get("/api/jobs").json()["items"]
    assert [item["result"] for item in listed] == [detail["result"]]


def test_other_operator_cannot_download(client, db, operator, redaktor, rendered):
    job = _reviewable(db, operator)
    assert log_in(client, "redaktor").status_code == 200
    _render(client, db, job)
    make_user(db, login="inny", role=Role.OPERATOR)
    assert log_in(client, "inny").status_code == 200
    assert client.get(f"/api/jobs/{job.id}/result").status_code == 404


def test_delete_result(client, db, operator, redaktor, rendered):
    job = _reviewable(db, operator)
    assert log_in(client, "redaktor").status_code == 200
    _render(client, db, job)
    path = get_vault(db).root / db.get(ResultFile, job.id).path

    response = client.delete(f"/api/jobs/{job.id}/result")

    assert response.status_code == 204
    db.expire_all()
    assert db.get(ResultFile, job.id) is None
    assert not path.exists()
    # Katalog wyników zadania znika w całości, razem z katalogiem próby.
    assert not path.parent.parent.exists()
    assert db.get(Job, job.id) is not None
    assert len(_audit(db, "result.deleted")) == 1
    assert client.get(f"/api/jobs/{job.id}/result").status_code == 404


def test_queue_outage_does_not_fail_approval(client, db, operator, redaktor):
    def broken(job_id, attempt):
        raise ConnectionError("Redis niedostępny")

    client.app.dependency_overrides[get_render_enqueue] = lambda: broken
    job = _reviewable(db, operator)
    assert log_in(client, "redaktor").status_code == 200

    response = client.post(f"/api/jobs/{job.id}/approve")

    assert response.status_code == 200, response.text
    assert response.json()["status"] == "zatwierdzone"
