import pytest
from fastapi.testclient import TestClient

import app.main as main


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("VELUM_DATABASE_URL", "postgresql+psycopg://u:p@db:5432/velum")
    monkeypatch.setenv("VELUM_REDIS_URL", "redis://redis:6379/0")
    main.get_settings.cache_clear()
    yield TestClient(main.create_app())
    main.get_settings.cache_clear()


def test_liveness_returns_ok(client):
    response = client.get("/api/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_ready_returns_ok_when_dependencies_up(client, monkeypatch):
    monkeypatch.setattr(main, "check_database", lambda url: True)
    monkeypatch.setattr(main, "check_redis", lambda url: True)

    response = client.get("/api/health/ready")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "database": True, "redis": True}


def test_ready_returns_503_when_database_down(client, monkeypatch):
    monkeypatch.setattr(main, "check_database", lambda url: False)
    monkeypatch.setattr(main, "check_redis", lambda url: True)

    response = client.get("/api/health/ready")

    assert response.status_code == 503
    assert response.json() == {"status": "error", "database": False, "redis": True}


def test_ready_returns_503_when_redis_down(client, monkeypatch):
    monkeypatch.setattr(main, "check_database", lambda url: True)
    monkeypatch.setattr(main, "check_redis", lambda url: False)

    response = client.get("/api/health/ready")

    assert response.status_code == 503
    assert response.json() == {"status": "error", "database": True, "redis": False}
