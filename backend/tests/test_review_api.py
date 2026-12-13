import io

import numpy as np
import pytest
from sqlalchemy import select

from app import analysis_store, processing
from app.api.jobs import get_render_enqueue
from app.models import AuditLog, Job, JobStatus, ResultFile, Role
from app.vault.service import get_vault
from tests.factories import log_in, make_job, make_user
from velum_engine.contract import AnalysisResult, SpeechSegment, Word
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


def _reviewable(db, owner, *, segments=(), **overrides) -> Job:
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
        **overrides,
    )
    vault = get_vault(db)
    vault.create(job)
    vault.write_original(job.id, buf)
    analysis_store.save_result(db, vault, job.id, AnalysisResult(segments=list(segments)))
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


class SilentVoice:
    def convert(self, mono16k, speaker):
        return np.zeros_like(mono16k)


def _render(client, db, job):
    assert client.post(f"/api/jobs/{job.id}/approve").status_code == 200
    processing.run_render(db, get_vault(db), job.id, 2, voice=lambda settings: SilentVoice())


def _pesel() -> SpeechSegment:
    text = "mój PESEL to 850 312 044 17 dziękuję".split()
    words = [
        Word(w, i * 100, (i + 1) * 100, is_pii=3 <= i <= 6, redacted=3 <= i <= 6)
        for i, w in enumerate(text)
    ]
    return SpeechSegment("SPEAKER_00", False, 0, 800, words)


def test_subtitles_download_marks_redactions(
    client, db, operator, redaktor, rendered, frozen_clock
):
    job = _reviewable(db, operator, segments=[_pesel()])
    assert log_in(client, "redaktor").status_code == 200
    _render(client, db, job)
    assert log_in(client, "operator").status_code == 200

    srt = client.get(f"/api/jobs/{job.id}/result/subtitles?format=srt")
    txt = client.get(f"/api/jobs/{job.id}/result/subtitles", params={"format": "txt"})

    assert srt.status_code == 200 and txt.status_code == 200
    assert "Mówca 1: mój PESEL to [usunięto] dziękuję" in srt.text
    assert "00:00:00,000 --> " in srt.text
    assert txt.text == "Mówca 1: mój PESEL to [usunięto] dziękuję\n"
    assert "850" not in srt.text + txt.text
    assert "wywiad_rynek_0312_anon_20261205.srt" in srt.headers["content-disposition"]
    assert "wywiad_rynek_0312_anon_20261205.txt" in txt.headers["content-disposition"]
    downloaded = _audit(db, "result.subtitles_downloaded")
    assert [(e.object_id, e.user_id) for e in downloaded] == [(str(job.id), operator.id)] * 2
    assert sorted(e.details["format"] for e in downloaded) == ["srt", "txt"]
    assert client.get(f"/api/jobs/{job.id}").json()["result"]["has_subtitles"] is True


def test_subtitles_require_result_permission(client, db, operator, redaktor, rendered):
    job = _reviewable(db, operator, segments=[_pesel()])
    assert log_in(client, "redaktor").status_code == 200
    _render(client, db, job)
    make_user(db, login="inny", role=Role.OPERATOR)
    assert log_in(client, "inny").status_code == 200

    response = client.get(f"/api/jobs/{job.id}/result/subtitles?format=srt")

    assert response.status_code == 404
    assert response.json()["detail"] == "Nie znaleziono zadania"
    assert _audit(db, "result.subtitles_downloaded") == []


@pytest.mark.parametrize(
    "config",
    [{"categories": ["twarze"]}, {"segments": []}],
    ids=["bez-kategorii-glos", "bez-wykrytej-mowy"],
)
def test_subtitles_not_found_for_job_without_speech(
    client, db, operator, redaktor, rendered, config
):
    job = _reviewable(db, operator, **config)
    assert log_in(client, "redaktor").status_code == 200
    _render(client, db, job)

    response = client.get(f"/api/jobs/{job.id}/result/subtitles?format=srt")

    assert response.status_code == 404
    assert response.json()["detail"] == "Zadanie bez napisów"
    assert client.get(f"/api/jobs/{job.id}").json()["result"]["has_subtitles"] is False


def test_subtitles_not_ready_before_render(client, db, operator, rendered):
    job = _reviewable(db, operator, segments=[_pesel()])
    assert log_in(client, "operator").status_code == 200

    response = client.get(f"/api/jobs/{job.id}/result/subtitles?format=srt")

    assert response.status_code == 404
    assert response.json()["detail"] == "Wynik nie jest gotowy"


def test_subtitles_unknown_format_rejected(client, db, operator, redaktor, rendered):
    job = _reviewable(db, operator, segments=[_pesel()])
    assert log_in(client, "redaktor").status_code == 200
    _render(client, db, job)

    assert client.get(f"/api/jobs/{job.id}/result/subtitles?format=vtt").status_code == 422
    assert client.get(f"/api/jobs/{job.id}/result/subtitles").status_code == 422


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
    job = _reviewable(db, operator, segments=[_pesel()])
    assert log_in(client, "redaktor").status_code == 200
    _render(client, db, job)
    result = db.get(ResultFile, job.id)
    path = get_vault(db).root / result.path
    srt = get_vault(db).root / result.subtitles_path
    assert srt.is_file() and srt.with_suffix(".txt").is_file()

    response = client.delete(f"/api/jobs/{job.id}/result")

    assert response.status_code == 204
    db.expire_all()
    assert db.get(ResultFile, job.id) is None
    assert not path.exists()
    assert not srt.exists() and not srt.with_suffix(".txt").exists()
    assert client.get(f"/api/jobs/{job.id}/result/subtitles?format=srt").status_code == 404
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
