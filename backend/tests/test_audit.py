from sqlalchemy import select

from app.audit import Action, record
from app.models import AuditLog, Role, User


def test_record_persists_event_with_fields(db):
    user = User(login="admin", password_hash="x", role=Role.ADMIN)
    db.add(user)
    db.flush()

    record(
        db,
        Action.USER_CREATED,
        user_id=user.id,
        ip="10.0.0.5",
        object_type="user",
        object_id=42,
        details={"role": "operator"},
    )
    db.commit()

    entry = db.scalars(select(AuditLog)).one()
    assert entry.action == "user.created"
    assert entry.user_id == user.id
    assert entry.ip == "10.0.0.5"
    assert entry.object_type == "user"
    assert entry.object_id == "42"
    assert entry.details == {"role": "operator"}


def test_record_is_rolled_back_with_operation(db):
    record(db, Action.LOGIN_FAILED, user_id=None, ip=None)
    db.rollback()

    assert db.scalars(select(AuditLog)).all() == []
