import pytest
import sqlalchemy
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError

from app.db import Base
from app.models import AuditLog, Role, User


def _user(login: str) -> User:
    return User(login=login, password_hash="x", role=Role.OPERATOR)


def test_login_must_be_unique(db):
    db.add(_user("jan"))
    db.commit()
    db.add(_user("jan"))

    with pytest.raises(IntegrityError):
        db.commit()


def test_login_must_be_lowercase(db):
    db.add(_user("Admin"))

    with pytest.raises(IntegrityError):
        db.commit()


def test_audit_log_rejects_update(db):
    db.add(AuditLog(action="auth.login_success"))
    db.commit()

    with pytest.raises(DBAPIError, match="nie może być modyfikowany"):
        db.execute(text("UPDATE audit_log SET action = 'x'"))


def test_audit_log_rejects_delete(db):
    db.add(AuditLog(action="auth.login_success"))
    db.commit()

    with pytest.raises(DBAPIError, match="nie może być modyfikowany"):
        db.execute(text("DELETE FROM audit_log"))


def test_migration_matches_models(postgres_url):
    engine = sqlalchemy.create_engine(postgres_url)
    try:
        with engine.connect() as connection:
            diff = compare_metadata(MigrationContext.configure(connection), Base.metadata)
    finally:
        engine.dispose()

    assert diff == []
