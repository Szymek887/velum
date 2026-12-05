import pytest

from app.retention import validate_job_retention

SEVEN_DAYS = 604_800


def test_job_retention_defaults_allow_up_to_seven_days(db):
    assert validate_job_retention(db, SEVEN_DAYS) == SEVEN_DAYS
    with pytest.raises(ValueError, match="od 5 s do 604800 s"):
        validate_job_retention(db, SEVEN_DAYS + 1)
