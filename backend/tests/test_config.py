from app.config import Settings


def test_settings_read_velum_prefixed_environment(monkeypatch):
    monkeypatch.setenv("VELUM_DATABASE_URL", "postgresql+psycopg://u:p@db:5432/velum")
    monkeypatch.setenv("VELUM_REDIS_URL", "redis://redis:6379/0")

    settings = Settings()

    assert settings.database_url == "postgresql+psycopg://u:p@db:5432/velum"
    assert settings.redis_url == "redis://redis:6379/0"
