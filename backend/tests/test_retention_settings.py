import pytest
from sqlalchemy import select

from app.models import AuditLog, Role
from app.retention import get_settings_row, validate_job_retention
from tests.factories import log_in, make_user

THREE_DAYS = 259_200
SEVEN_DAYS = 604_800


@pytest.fixture
def admin(client, db):
    user = make_user(db, login="admin", role=Role.ADMIN)
    assert log_in(client, "admin").status_code == 200
    return user


def test_admin_updates_retention_settings(client, db, admin):
    response = client.put(
        "/api/settings/retention", json={"default_retention_s": 3600, "max_retention_s": 86_400}
    )

    assert response.status_code == 200
    assert response.json() == {
        "default_retention_s": 3600,
        "max_retention_s": 86_400,
        "min_retention_s": 5,
        "limit_retention_s": SEVEN_DAYS,
    }
    db.expire_all()
    row = get_settings_row(db)
    assert (row.default_retention_s, row.max_retention_s) == (3600, 86_400)
    entry = db.scalars(select(AuditLog).where(AuditLog.action == "settings.updated")).one()
    assert entry.user_id == admin.id
    assert entry.object_type == "settings"
    assert entry.details == {
        "default_retention_s": {"old": THREE_DAYS, "new": 3600},
        "max_retention_s": {"old": SEVEN_DAYS, "new": 86_400},
    }


@pytest.mark.parametrize("role", [Role.OPERATOR, Role.REDAKTOR, Role.IOD])
def test_non_admin_cannot_update_retention_settings(client, db, role):
    make_user(db, login="uzytkownik", role=role)
    assert log_in(client, "uzytkownik").status_code == 200

    response = client.put(
        "/api/settings/retention", json={"default_retention_s": 3600, "max_retention_s": 86_400}
    )

    assert response.status_code == 403
    db.expire_all()
    assert get_settings_row(db).default_retention_s == THREE_DAYS


def test_anonymous_cannot_read_retention_settings(client):
    assert client.get("/api/settings/retention").status_code == 401


@pytest.mark.parametrize("role", list(Role))
def test_any_logged_in_role_reads_retention_settings(client, db, role):
    make_user(db, login="uzytkownik", role=role)
    assert log_in(client, "uzytkownik").status_code == 200

    response = client.get("/api/settings/retention")

    assert response.status_code == 200
    assert response.json() == {
        "default_retention_s": THREE_DAYS,
        "max_retention_s": SEVEN_DAYS,
        "min_retention_s": 5,
        "limit_retention_s": SEVEN_DAYS,
    }


@pytest.mark.parametrize(
    ("default", "maximum"),
    [(7200, 3600), (3600, SEVEN_DAYS + 1), (4, 3600)],
    ids=["default>max", "max>7dni", "default<5"],
)
def test_invalid_settings_rejected(client, db, admin, default, maximum):
    response = client.put(
        "/api/settings/retention", json={"default_retention_s": default, "max_retention_s": maximum}
    )

    assert response.status_code == 422
    assert response.json()["detail"] == "Retencja: 5 s ≤ domyślna ≤ maksymalna ≤ 604800 s"
    db.expire_all()
    assert get_settings_row(db).default_retention_s == THREE_DAYS
    assert db.scalars(select(AuditLog).where(AuditLog.action == "settings.updated")).all() == []


def test_job_retention_validated_against_admin_maximum(client, db, admin):
    response = client.put(
        "/api/settings/retention",
        json={"default_retention_s": 3600, "max_retention_s": THREE_DAYS},
    )
    assert response.status_code == 200
    db.expire_all()

    for invalid in (SEVEN_DAYS, 2):
        with pytest.raises(ValueError, match="od 5 s do 259200 s"):
            validate_job_retention(db, invalid)
    assert validate_job_retention(db, THREE_DAYS) == THREE_DAYS
    assert validate_job_retention(db, 5) == 5


def test_job_retention_defaults_allow_up_to_seven_days(db):
    assert validate_job_retention(db, SEVEN_DAYS) == SEVEN_DAYS
    with pytest.raises(ValueError, match="od 5 s do 604800 s"):
        validate_job_retention(db, SEVEN_DAYS + 1)
