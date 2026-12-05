import pytest
from sqlalchemy import select

from app.cli import create_admin
from app.models import AuditLog, Role, User
from app.security import passwords


def test_create_admin_creates_account_requiring_setup(db):
    password = create_admin(db, "Szef")

    user = db.scalars(select(User).where(User.login == "szef")).one()
    assert user.role == Role.ADMIN
    assert user.must_change_password is True
    assert user.totp_secret is None
    assert passwords.verify_password(user.password_hash, password)
    entry = db.scalars(select(AuditLog)).one()
    assert (entry.action, entry.user_id) == ("user.created", None)
    assert entry.details == {"role": "admin", "source": "cli"}


def test_create_admin_rejects_existing_login(db):
    create_admin(db, "szef")

    with pytest.raises(ValueError, match="Login jest już zajęty"):
        create_admin(db, "szef")
