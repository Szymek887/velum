import io
from datetime import timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import jobs, retention
from app.crypto.keys import KeyProvider
from app.models import AuditLog, Job, JobStatus, Role, VaultEntry
from app.retention import REVIEW_TIMEOUT, SweepReport, sweep
from app.vault.service import Vault
from tests.factories import make_job, make_user

KEYS = KeyProvider(bytes(range(32)))
ORIGINAL = b"Jan Kowalski mowi do kamery. " * 1000


@pytest.fixture
def vault(db, tmp_path) -> Vault:
    return Vault(db, KEYS, tmp_path)


@pytest.fixture
def owner(db):
    return make_user(db, login="operator", role=Role.OPERATOR)


def _job_in_review(db, vault, owner, *, retention_s: int) -> Job:
    job = make_job(db, owner=owner, status=JobStatus.ANALIZA, retention_s=retention_s)
    vault.create(job)
    vault.write_original(job.id, io.BytesIO(ORIGINAL))
    jobs.mark_analyzed(job)
    db.commit()
    return job


def _approved_job(db, vault, owner, *, retention_s: int) -> Job:
    """Zadanie zatwierdzone, którego wynik został już wyrenderowany."""
    job = _job_in_review(db, vault, owner, retention_s=retention_s)
    jobs.approve(job)
    job.status = JobStatus.GOTOWE
    db.commit()
    return job


def _job_dir(tmp_path, job: Job):
    return tmp_path / "vault" / str(job.id)


def _audit(db, action: str) -> list[AuditLog]:
    return list(db.scalars(select(AuditLog).where(AuditLog.action == action)))


def test_data_deleted_within_a_minute_after_5_second_retention(
    db, vault, owner, frozen_clock, tmp_path
):
    # T-18: retencja 5 s, harmonogram co 30 s → dane usunięte najpóźniej po minucie.
    job = _approved_job(db, vault, owner, retention_s=5)

    frozen_clock.advance(timedelta(seconds=4))
    assert sweep(db, vault).shredded == 0
    assert _job_dir(tmp_path, job).exists()

    frozen_clock.advance(timedelta(seconds=31))
    report = sweep(db, vault)

    assert report.shredded == 1
    db.expire_all()
    assert db.get(VaultEntry, job.id) is None
    assert not _job_dir(tmp_path, job).exists()
    kept = db.get(Job, job.id)
    assert kept is not None
    assert kept.status == JobStatus.GOTOWE


@pytest.mark.parametrize("status", [JobStatus.ZATWIERDZONE, JobStatus.EKSPORT])
def test_original_kept_until_export_finishes(db, vault, owner, frozen_clock, tmp_path, status):
    # Rozdz. 7.2: oryginał jest potrzebny do eksportu; render czekający w kolejce nie może
    # go stracić, nawet gdy retencja już minęła.
    job = _approved_job(db, vault, owner, retention_s=5)
    job.status = status
    db.commit()
    frozen_clock.advance(timedelta(minutes=10))

    assert sweep(db, vault).shredded == 0
    assert _job_dir(tmp_path, job).exists()

    job.status = JobStatus.GOTOWE
    db.commit()
    assert sweep(db, vault).shredded == 1


def test_failed_job_data_deleted_after_retention(db, vault, owner, frozen_clock, tmp_path):
    # Zadanie w stanie błędu nie może trzymać oryginału bez końca (rozdz. 1, NF-14).
    job = make_job(db, owner=owner, status=JobStatus.ANALIZA, retention_s=60)
    vault.create(job)
    vault.write_original(job.id, io.BytesIO(ORIGINAL))
    jobs.mark_failed(job)
    db.commit()
    assert job.status == JobStatus.BLAD

    frozen_clock.advance(timedelta(seconds=59))
    assert sweep(db, vault).shredded == 0
    frozen_clock.advance(timedelta(seconds=31))
    assert sweep(db, vault).shredded == 1
    assert not _job_dir(tmp_path, job).exists()


def test_data_kept_until_7_day_retention_ends(db, vault, owner, frozen_clock, tmp_path):
    # T-18: retencja 7 dni.
    job = _approved_job(db, vault, owner, retention_s=604_800)

    frozen_clock.advance(timedelta(days=6, hours=23))
    assert sweep(db, vault) == SweepReport(expired_reviews=0, shredded=0, orphans_removed=0)
    assert _job_dir(tmp_path, job).exists()

    frozen_clock.advance(timedelta(hours=1, seconds=30))
    assert sweep(db, vault).shredded == 1
    db.expire_all()
    assert db.get(VaultEntry, job.id) is None
    assert not _job_dir(tmp_path, job).exists()


def test_unreviewed_job_expires_after_7_days(db, vault, owner, frozen_clock, tmp_path):
    # T-30: zadanie bez przeglądu przez 7 dni wygasa, a jego dane są usuwane.
    job = _job_in_review(db, vault, owner, retention_s=604_800)

    frozen_clock.advance(REVIEW_TIMEOUT - timedelta(seconds=1))
    assert sweep(db, vault).expired_reviews == 0
    db.expire_all()
    assert db.get(Job, job.id).status == JobStatus.DO_PRZEGLADU

    frozen_clock.advance(timedelta(seconds=31))
    report = sweep(db, vault)

    assert (report.expired_reviews, report.shredded) == (1, 1)
    db.expire_all()
    assert db.get(Job, job.id).status == JobStatus.WYGASLE
    assert db.get(VaultEntry, job.id) is None
    assert not _job_dir(tmp_path, job).exists()
    [expired] = _audit(db, "job.expired")
    assert expired.object_id == str(job.id)
    [shredded] = _audit(db, "vault.shredded")
    assert shredded.details == {"reason": "review_timeout"}


def test_purge_hooks_run_before_shredding(db, vault, owner, frozen_clock, monkeypatch):
    job = _approved_job(db, vault, owner, retention_s=5)
    calls = []

    def hook(session: Session, job_id):
        calls.append((job_id, session.get(VaultEntry, job_id) is not None))

    monkeypatch.setattr(retention, "PURGE_HOOKS", [hook])
    frozen_clock.advance(timedelta(seconds=30))

    sweep(db, vault)

    assert calls == [(job.id, True)]


def test_sweep_is_idempotent(db, vault, owner, frozen_clock):
    _approved_job(db, vault, owner, retention_s=5)
    _job_in_review(db, vault, owner, retention_s=5)
    frozen_clock.advance(REVIEW_TIMEOUT + timedelta(seconds=30))

    first = sweep(db, vault)
    audit_count = len(list(db.scalars(select(AuditLog))))
    second = sweep(db, vault)

    assert (first.expired_reviews, first.shredded) == (1, 2)
    assert second == SweepReport(expired_reviews=0, shredded=0, orphans_removed=0)
    assert len(list(db.scalars(select(AuditLog)))) == audit_count


def test_deletions_are_audited_without_personal_data(db, vault, owner, frozen_clock):
    job = _approved_job(db, vault, owner, retention_s=5)
    frozen_clock.advance(timedelta(seconds=30))

    sweep(db, vault)

    [entry] = _audit(db, "vault.shredded")
    assert entry.user_id is None
    assert entry.object_type == "job"
    assert entry.object_id == str(job.id)
    assert entry.details == {"reason": "retention"}


def test_job_without_vault_is_not_reported_as_shredded(db, owner, vault, frozen_clock):
    job = make_job(db, owner=owner, status=JobStatus.DO_PRZEGLADU, retention_s=5)
    jobs.approve(job)
    db.commit()
    frozen_clock.advance(timedelta(seconds=30))

    assert sweep(db, vault).shredded == 0
    assert _audit(db, "vault.shredded") == []


def test_sweep_removes_orphan_directories(db, vault, tmp_path):
    orphan = tmp_path / "vault" / "00000000-0000-0000-0000-000000000001"
    orphan.mkdir(parents=True)

    assert sweep(db, vault).orphans_removed == 0
    assert orphan.exists()

    report = sweep(db, vault, orphan_min_age_s=0)

    assert report.orphans_removed == 1
    assert not orphan.exists()


def test_beat_schedules_sweep_every_30_seconds():
    from app.worker import celery_app

    entry = celery_app.conf.beat_schedule["retention-sweep"]
    assert entry["task"] == "velum.retention.sweep"
    assert entry["schedule"] == 30.0
    assert "app.tasks" in celery_app.conf.include


def test_concurrent_sweeps_do_not_double_process(db, vault, owner, frozen_clock, tmp_path):
    job = _approved_job(db, vault, owner, retention_s=5)
    frozen_clock.advance(timedelta(seconds=30))
    other = Session(bind=db.get_bind())
    try:
        # Inny przebieg trzyma blokadę wiersza zadania.
        other.execute(select(Job).where(Job.id == job.id).with_for_update())

        assert sweep(db, vault).shredded == 0
        assert _job_dir(tmp_path, job).exists()
    finally:
        other.rollback()
        other.close()

    assert sweep(db, vault).shredded == 1


def test_retention_sweep_task_runs_sweep(db, owner, frozen_clock, tmp_path, monkeypatch):
    import app.tasks

    job = _approved_job(db, Vault(db, KEYS, tmp_path), owner, retention_s=5)
    frozen_clock.advance(timedelta(seconds=30))
    monkeypatch.setattr(app.tasks, "get_engine", lambda: db.get_bind())
    monkeypatch.setattr(app.tasks, "get_vault", lambda session: Vault(session, KEYS, tmp_path))

    result = app.tasks.retention_sweep.apply().get()

    assert result == {
        "expired_reviews": 0,
        "shredded": 1,
        "orphans_removed": 0,
        "uploads_removed": 0,
    }
    db.expire_all()
    assert db.get(VaultEntry, job.id) is None
