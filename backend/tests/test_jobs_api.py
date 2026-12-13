import io
import uuid

import numpy as np
import pytest
from sqlalchemy import select

from app.api.jobs import get_enqueue
from app.models import AuditLog, Job, JobStatus, Role, Upload, VaultEntry
from tests.factories import log_in, make_user
from velum_engine.testing import make_media


@pytest.fixture
def queued(client):
    calls: list[tuple[uuid.UUID, int]] = []
    client.app.dependency_overrides[get_enqueue] = lambda: (
        lambda job_id, attempt: calls.append((job_id, attempt))
    )
    return calls


@pytest.fixture
def operator(client, db):
    user = make_user(db, login="operator", role=Role.OPERATOR)
    assert log_in(client, "operator").status_code == 200
    return user


def _bytes(**kwargs) -> bytes:
    buf = io.BytesIO()
    make_media(buf, **kwargs)
    return buf.getvalue()


def _upload(client, data: bytes, name: str = "wywiad_rynek_0312.mp4", complete=True) -> str:
    created = client.post("/api/uploads", json={"filename": name, "size": len(data)})
    assert created.status_code == 201, created.text
    upload_id = created.json()["id"]
    response = client.put(f"/api/uploads/{upload_id}", content=data, headers={"Upload-Offset": "0"})
    assert response.status_code == 200, response.text
    if complete:
        client.post(f"/api/uploads/{upload_id}/complete")
    return upload_id


def _create(client, upload_ids, **config):
    return client.post("/api/jobs", json={"upload_ids": upload_ids, **config})


def test_batch_with_avi_and_two_valid_files(client, db, operator, queued):
    avi = _upload(client, _bytes(fmt="avi", video="mpeg4", audio=None), "kamera.mp4")
    mp4 = _upload(client, _bytes(), "wywiad.mp4")
    mov = _upload(client, _bytes(fmt="mov", video="libx265"), "plener.mov")

    response = _create(client, [avi, mp4, mov])

    assert response.status_code == 200, response.text
    body = response.json()
    results = body["results"]
    assert [r["upload_id"] for r in results] == [avi, mp4, mov]
    assert results[0]["job_id"] is None and results[0]["error"]
    assert results[1]["job_id"] == mp4 and results[2]["job_id"] == mov
    jobs = [db.get(Job, uuid.UUID(r["job_id"])) for r in results[1:]]
    assert {job.batch_id for job in jobs} == {uuid.UUID(body["batch_id"])}
    assert [job.container.value for job in jobs] == ["mp4", "mov"]
    assert all(
        (job.status, job.attempt, job.stage_attempt) == (JobStatus.W_KOLEJCE, 1, 1) for job in jobs
    )
    assert all(db.get(VaultEntry, job.id) is not None for job in jobs)
    assert db.get(Upload, uuid.UUID(mp4)) is None
    assert queued == [(job.id, 1) for job in jobs]


def test_single_file_has_no_batch(client, db, operator, queued):
    response = _create(client, [_upload(client, _bytes())])
    assert response.json()["batch_id"] is None


def test_eleven_files_rejected(client, operator, queued):
    assert _create(client, [str(uuid.uuid4()) for _ in range(11)]).status_code == 422


def test_duplicate_upload_ids_rejected(client, operator, queued):
    upload_id = str(uuid.uuid4())
    assert _create(client, [upload_id, upload_id]).status_code == 422


def test_mp3_gets_voice_only(client, db, operator, queued):
    mp3 = _upload(client, _bytes(fmt="mp3", video=None, audio="libmp3lame"), "audio.mp3")
    response = _create(client, [mp3])
    job = db.get(Job, uuid.UUID(response.json()["results"][0]["job_id"]))
    assert job.categories == ["glos"]
    assert job.video_codec.value == "brak" and job.width is None


def test_mp3_without_voice_category_rejected_per_file(client, db, operator, queued):
    mp3 = _upload(client, _bytes(fmt="mp3", video=None, audio="libmp3lame"), "audio.mp3")
    mp4 = _upload(client, _bytes())
    results = _create(client, [mp3, mp4], categories=["twarze"]).json()["results"]
    assert results[0]["error"] == "Dla pliku MP3 dostępna jest tylko kategoria Głos"
    assert results[1]["job_id"] == mp4


def test_retention_above_admin_max_rejected(client, operator, queued):
    upload_id = _upload(client, _bytes())
    response = _create(client, [upload_id], retention_s=604_801)
    assert response.status_code == 422
    assert "Retencja" in response.json()["detail"]


def test_default_retention_from_settings(client, db, operator, queued):
    response = _create(client, [_upload(client, _bytes())])
    job = db.get(Job, uuid.UUID(response.json()["results"][0]["job_id"]))
    assert job.retention_s == 259_200


def test_config_stored(client, db, operator, queued):
    response = _create(
        client,
        [_upload(client, _bytes())],
        categories=["twarze", "glos"],
        text_strict_mode=True,
        language="pl",
        retention_s=3600,
        mask_style="pikselizacja",
        audio_redaction="cisza",
    )
    job = db.get(Job, uuid.UUID(response.json()["results"][0]["job_id"]))
    assert sorted(job.categories) == ["glos", "twarze"]
    assert (job.language.value, job.retention_s, job.text_strict_mode) == ("pl", 3600, True)
    assert (job.mask_style.value, job.audio_redaction.value) == ("pikselizacja", "cisza")
    assert job.source == "wywiad_rynek_0312.mp4"
    assert job.media["frame_count"] == 25


def test_empty_categories_rejected(client, operator, queued):
    assert _create(client, [str(uuid.uuid4())], categories=[]).status_code == 422


def _reporter(db, *, voice: bool = False) -> int:
    from app import reporters
    from app.crypto.keys import get_key_provider

    admin = make_user(db, login=f"admin{uuid.uuid4().hex[:6]}", role=Role.ADMIN)
    vectors = np.eye(3, 512, dtype=np.float32)
    profile = reporters.create(
        db, get_key_provider(), name="Anna", embeddings=vectors, created_by=admin
    )
    if voice:
        reporters.set_voice(db, get_key_provider(), profile, np.eye(1, 192, dtype=np.float32)[0])
    db.commit()
    return profile.id


def test_job_with_unknown_reporter_rejected(client, operator, queued):
    response = _create(client, [_upload(client, _bytes())], reporter_ids=[3])
    assert response.status_code == 422
    assert response.json()["detail"] == "Nieznany profil reportera"
    assert queued == []


def test_job_with_existing_reporter_accepted(client, db, operator, queued):
    reporter = _reporter(db)

    response = _create(client, [_upload(client, _bytes())], reporter_ids=[reporter])

    assert response.status_code == 200, response.text
    job_id = response.json()["results"][0]["job_id"]
    assert db.get(Job, uuid.UUID(job_id)).reporter_ids == [reporter]


def test_mp3_requires_voice_sample(client, db, operator, queued):
    # WF-09: dla MP3 tylko profil z próbką głosu; pozostałe pliki partii przechodzą.
    reporter = _reporter(db)
    mp3 = _upload(client, _bytes(fmt="mp3", video=None, audio="libmp3lame"), "audio.mp3")
    mp4 = _upload(client, _bytes(), "wywiad.mp4")

    results = _create(client, [mp3, mp4], reporter_ids=[reporter]).json()["results"]

    assert results[0]["error"] == "Profil reportera bez próbki głosu"
    assert results[0]["job_id"] is None
    assert results[1]["job_id"] is not None and results[1]["error"] is None


def test_mp3_with_voice_sample_accepted(client, db, operator, queued):
    reporter = _reporter(db, voice=True)
    mp3 = _upload(client, _bytes(fmt="mp3", video=None, audio="libmp3lame"), "audio.mp3")

    results = _create(client, [mp3], reporter_ids=[reporter]).json()["results"]

    assert results[0]["job_id"] is not None


def test_unfinished_upload_reported_per_file(client, operator, queued):
    pending = _upload(client, _bytes(), complete=False)
    results = _create(client, [pending]).json()["results"]
    assert results[0]["error"] == "Plik nie został wgrany ani sprawdzony"


def test_cannot_use_someone_elses_upload(client, db, operator, queued):
    upload_id = _upload(client, _bytes())
    make_user(db, login="inny", role=Role.OPERATOR)
    assert log_in(client, "inny").status_code == 200
    results = _create(client, [upload_id]).json()["results"]
    assert results[0]["job_id"] is None


def test_operator_sees_only_own_jobs(client, db, operator, queued):
    own = _create(client, [_upload(client, _bytes())]).json()["results"][0]["job_id"]
    make_user(db, login="inny", role=Role.OPERATOR)
    assert log_in(client, "inny").status_code == 200
    _create(client, [_upload(client, _bytes())])

    listing = client.get("/api/jobs").json()
    assert listing["total"] == 1
    assert client.get(f"/api/jobs/{own}").status_code == 404


def test_redaktor_sees_all_jobs(client, db, operator, queued):
    job_id = _create(client, [_upload(client, _bytes())]).json()["results"][0]["job_id"]
    make_user(db, login="redaktor", role=Role.REDAKTOR)
    assert log_in(client, "redaktor").status_code == 200

    listing = client.get("/api/jobs").json()
    assert listing["total"] == 1
    detail = client.get(f"/api/jobs/{job_id}").json()
    assert detail["status"] == "w_kolejce"
    assert detail["progress"] == 0 and detail["result"] is None
    assert detail["width"] == 1280 and detail["categories"] == ["twarze", "tekst", "glos"]


def test_iod_cannot_list_jobs(client, db):
    make_user(db, login="iod", role=Role.IOD)
    assert log_in(client, "iod").status_code == 200
    assert client.get("/api/jobs").status_code == 403


def test_job_creation_is_audited_without_filename(client, db, operator, queued):
    _create(client, [_upload(client, _bytes())])
    entry = db.scalars(select(AuditLog).where(AuditLog.action == "job.created")).one()
    assert "wywiad" not in str(entry.details)
    assert entry.details["container"] == "mp4"


def test_queue_outage_does_not_fail_job_creation(client, db, operator):
    def broken(job_id, attempt):
        raise ConnectionError("Redis niedostępny")

    client.app.dependency_overrides[get_enqueue] = lambda: broken
    first, second = _upload(client, _bytes()), _upload(client, _bytes())

    response = _create(client, [first, second])

    assert response.status_code == 200, response.text
    results = response.json()["results"]
    assert [r["job_id"] for r in results] == [first, second]
    # Zadania czekają; watchdog zleci je ponownie.
    assert all(db.get(Job, uuid.UUID(r["job_id"])).status == JobStatus.W_KOLEJCE for r in results)


def test_failed_job_creation_keeps_upload_for_retry(client, db, operator, queued, monkeypatch):
    from app.api import jobs as jobs_api

    upload_id = _upload(client, _bytes())
    real_record = jobs_api.audit.record

    def failing_record(*args, **kwargs):
        raise RuntimeError("awaria zapisu")

    monkeypatch.setattr(jobs_api.audit, "record", failing_record)
    failed = _create(client, [upload_id])

    assert failed.status_code == 200, failed.text
    assert failed.json()["results"][0]["error"] == "Nie udało się utworzyć zadania"
    db.expire_all()
    assert db.get(Job, uuid.UUID(upload_id)) is None
    assert db.get(VaultEntry, uuid.UUID(upload_id)) is None
    # Wysyłka nadal jest kompletna i sprawdzona, a jej plik wrócił na miejsce.
    status = client.get(f"/api/uploads/{upload_id}").json()
    assert status["complete"] is True

    monkeypatch.setattr(jobs_api.audit, "record", real_record)
    retried = _create(client, [upload_id])

    assert retried.json()["results"][0]["job_id"] == upload_id
    db.expire_all()
    assert db.get(Job, uuid.UUID(upload_id)).status == JobStatus.W_KOLEJCE


def test_job_with_repeated_reporter_rejected(client, db, operator, queued):
    reporter = _reporter(db)

    response = _create(client, [_upload(client, _bytes())], reporter_ids=[reporter, reporter])

    assert response.status_code == 422


def test_job_with_too_many_reporters_rejected(client, operator, queued):
    from app.api.jobs import MAX_REPORTERS

    ids = list(range(1, MAX_REPORTERS + 2))
    response = _create(client, [_upload(client, _bytes())], reporter_ids=ids)

    assert response.status_code == 422


def test_jobs_filter_many_statuses(client, db, operator):
    from tests.factories import make_job

    for job_status in (JobStatus.W_KOLEJCE, JobStatus.DO_PRZEGLADU, JobStatus.GOTOWE):
        make_job(db, owner=operator, status=job_status)
    db.commit()

    response = client.get("/api/jobs", params=[("status", "w_kolejce"), ("status", "gotowe")])
    assert response.status_code == 200, response.text
    page = response.json()

    assert page["total"] == 2
    assert {item["status"] for item in page["items"]} == {"w_kolejce", "gotowe"}
