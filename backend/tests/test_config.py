import pytest
from pydantic import ValidationError

from app.config import Settings


def test_settings_read_velum_prefixed_environment(monkeypatch):
    monkeypatch.setenv("VELUM_DATABASE_URL", "postgresql+psycopg://u:p@db:5432/velum")
    monkeypatch.setenv("VELUM_REDIS_URL", "redis://redis:6379/0")

    settings = Settings()

    assert settings.database_url == "postgresql+psycopg://u:p@db:5432/velum"
    assert settings.redis_url == "redis://redis:6379/0"


def _settings(**overrides) -> Settings:
    return Settings(
        database_url="postgresql+psycopg://u:p@db:5432/velum",
        redis_url="redis://redis:6379/0",
        master_key_file="/run/secrets/velum_master_key",
        **overrides,
    )


def test_reporter_thresholds_default_ok():
    settings = _settings()
    assert settings.reporter_review <= settings.reporter_accept


@pytest.mark.parametrize(
    "overrides",
    [
        # Odwrócone progi: niepewne dopasowanie odsłaniałoby twarz bez oznaczenia do przeglądu.
        {"reporter_accept": 0.30, "reporter_review": 0.45},
        {"reporter_accept": 1.5},
        {"reporter_review": -0.1},
    ],
)
def test_invalid_reporter_thresholds_rejected(overrides):
    with pytest.raises(ValidationError):
        _settings(**overrides)
