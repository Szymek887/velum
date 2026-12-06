from datetime import timedelta

import pytest

from app import jobs
from app.models import JobStatus, JobType, Role, VaultEntry
from tests.factories import make_job, make_user

RETENTION = 3600


@pytest.fixture
def owner(db):
    return make_user(db, login="operator", role=Role.OPERATOR)


def _with_vault_entry(db, job):
    db.add(VaultEntry(job_id=job.id, wrapped_key=b"k"))
    db.commit()
    return job


def test_mark_analyzed_moves_to_review(db, owner, frozen_clock):
    job = make_job(db, owner=owner, status=JobStatus.ANALIZA)

    jobs.mark_analyzed(job)

    assert job.status == JobStatus.DO_PRZEGLADU
    assert job.analyzed_at == frozen_clock.now
    assert job.expires_at is None


def test_mark_analyzed_requires_analysis_state(db, owner):
    job = make_job(db, owner=owner, status=JobStatus.W_KOLEJCE)

    with pytest.raises(ValueError, match="Niedozwolona zmiana stanu zadania"):
        jobs.mark_analyzed(job)


def test_approve_starts_retention_from_approval(db, owner, frozen_clock):
    t0 = frozen_clock.now
    job = make_job(db, owner=owner, status=JobStatus.ANALIZA, retention_s=RETENTION)
    _with_vault_entry(db, job)
    jobs.mark_analyzed(job)
    frozen_clock.advance(timedelta(hours=2))

    jobs.approve(job)
    db.commit()

    expected = t0 + timedelta(hours=2) + timedelta(seconds=RETENTION)
    assert job.status == JobStatus.ZATWIERDZONE
    assert job.approved_at == t0 + timedelta(hours=2)
    assert job.expires_at == expected
    db.expire_all()
    assert db.get(VaultEntry, job.id).expires_at == expected


def test_reject_starts_retention(db, owner, frozen_clock):
    job = make_job(db, owner=owner, status=JobStatus.DO_PRZEGLADU, retention_s=RETENTION)
    _with_vault_entry(db, job)

    jobs.reject(job)
    db.commit()

    expected = frozen_clock.now + timedelta(seconds=RETENTION)
    assert job.status == JobStatus.ODRZUCONE
    assert job.approved_at is None
    assert job.expires_at == expected
    db.expire_all()
    assert db.get(VaultEntry, job.id).expires_at == expected


def test_end_stream_starts_retention_from_end(db, owner, frozen_clock):
    job = make_job(
        db, owner=owner, job_type=JobType.TRANSMISJA, status=JobStatus.ANALIZA, retention_s=5
    )
    _with_vault_entry(db, job)
    frozen_clock.advance(timedelta(minutes=45))

    jobs.end_stream(job)
    db.commit()

    assert job.ended_at == frozen_clock.now
    assert job.expires_at == frozen_clock.now + timedelta(seconds=5)
    db.expire_all()
    assert db.get(VaultEntry, job.id).expires_at == job.expires_at


def test_end_stream_twice_is_rejected(db, owner):
    job = make_job(db, owner=owner, job_type=JobType.TRANSMISJA, status=JobStatus.ANALIZA)
    jobs.end_stream(job)

    with pytest.raises(ValueError, match="Niedozwolona zmiana stanu zadania"):
        jobs.end_stream(job)


def test_expire_unreviewed_marks_job_expired_now(db, owner, frozen_clock):
    job = make_job(db, owner=owner, status=JobStatus.DO_PRZEGLADU)
    _with_vault_entry(db, job)

    jobs.expire_unreviewed(job)
    db.commit()

    assert job.status == JobStatus.WYGASLE
    assert job.expires_at == frozen_clock.now
    db.expire_all()
    assert db.get(VaultEntry, job.id).expires_at == frozen_clock.now


def test_transition_without_vault_entry_sets_only_job(db, owner, frozen_clock):
    job = make_job(db, owner=owner, status=JobStatus.DO_PRZEGLADU, retention_s=RETENTION)

    jobs.approve(job)
    db.commit()

    assert job.expires_at == frozen_clock.now + timedelta(seconds=RETENTION)


@pytest.mark.parametrize(
    "status", [s for s in JobStatus if s != JobStatus.DO_PRZEGLADU], ids=lambda s: s.value
)
@pytest.mark.parametrize("transition", ["approve", "reject", "expire_unreviewed"])
def test_review_transitions_require_review_state(db, owner, status, transition):
    job = make_job(db, owner=owner, status=status)

    with pytest.raises(ValueError, match="Niedozwolona zmiana stanu zadania"):
        getattr(jobs, transition)(job)

    assert job.status == status
    assert job.expires_at is None


def test_end_stream_rejects_file_job(db, owner):
    job = make_job(db, owner=owner, job_type=JobType.PLIK, status=JobStatus.ANALIZA)

    with pytest.raises(ValueError, match="Niedozwolona zmiana stanu zadania"):
        jobs.end_stream(job)

    assert job.ended_at is None
