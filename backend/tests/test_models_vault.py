from pathlib import Path

import pytest
import sqlalchemy
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from app.models import (
    RETENTION_MAX_S,
    RETENTION_MIN_S,
    Job,
    JobStatus,
    JobType,
    Role,
    SystemSettings,
    User,
    VaultEntry,
)
from app.models.settings import DEFAULT_RETENTION_S


def _owner(db) -> User:
    user = User(login="operator", password_hash="x", role=Role.OPERATOR)
    db.add(user)
    db.commit()
    return user


def _job(owner: User, retention_s: int = DEFAULT_RETENTION_S) -> Job:
    return Job(owner_id=owner.id, type=JobType.PLIK, retention_s=retention_s, source="a.mp4")


def test_job_defaults(db):
    job = _job(_owner(db))
    db.add(job)
    db.commit()

    assert job.id is not None
    assert job.status == JobStatus.W_KOLEJCE
    assert job.key_id == "master-v1"
    assert job.created_at is not None
    assert job.expires_at is None


@pytest.mark.parametrize("retention_s", [RETENTION_MIN_S - 1, RETENTION_MAX_S + 1])
def test_job_retention_out_of_bounds_rejected_by_database(db, retention_s):
    db.add(_job(_owner(db), retention_s))

    with pytest.raises(IntegrityError):
        db.commit()


@pytest.mark.parametrize("retention_s", [RETENTION_MIN_S, RETENTION_MAX_S])
def test_job_retention_bounds_accepted_by_database(db, retention_s):
    db.add(_job(_owner(db), retention_s))
    db.commit()


def test_vault_entry_algorithm_is_fixed(db):
    job = _job(_owner(db))
    db.add(job)
    db.commit()
    db.add(VaultEntry(job_id=job.id, wrapped_key=b"k", algorithm="AES-128-CBC"))

    with pytest.raises(IntegrityError):
        db.commit()


def test_vault_entry_default_algorithm(db):
    job = _job(_owner(db))
    db.add(job)
    db.commit()
    entry = VaultEntry(job_id=job.id, wrapped_key=b"k")
    db.add(entry)
    db.commit()

    assert entry.algorithm == "AES-256-GCM"


def test_settings_row_seeded_by_migration(postgres_url):
    from alembic import command
    from alembic.config import Config

    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", postgres_url)
    config.attributes["configure_logger"] = False
    command.downgrade(config, "0001")
    command.upgrade(config, "head")

    engine = sqlalchemy.create_engine(postgres_url)
    try:
        with engine.connect() as connection:
            rows = connection.execute(
                text("SELECT id, default_retention_s, max_retention_s FROM system_settings")
            ).all()
    finally:
        engine.dispose()

    assert rows == [(1, DEFAULT_RETENTION_S, RETENTION_MAX_S)]
    assert DEFAULT_RETENTION_S == 259_200


def test_db_fixture_restores_settings_row(db):
    settings = db.scalars(select(SystemSettings)).one()

    assert (settings.id, settings.default_retention_s, settings.max_retention_s) == (
        1,
        259_200,
        604_800,
    )


def test_settings_default_cannot_exceed_max(db):
    # PostgreSQL sprawdza CHECK już przy wykonaniu zapytania.
    with pytest.raises(IntegrityError):
        db.execute(
            text("UPDATE system_settings SET default_retention_s = 7200, max_retention_s = 3600")
        )


def test_settings_max_cannot_exceed_seven_days(db):
    with pytest.raises(IntegrityError):
        db.execute(text("UPDATE system_settings SET max_retention_s = 604801"))


def test_settings_single_row(db):
    with pytest.raises(IntegrityError):
        db.execute(
            text(
                "INSERT INTO system_settings (id, default_retention_s, max_retention_s, updated_at)"
                " VALUES (2, 3600, 7200, now())"
            )
        )
