import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.main import create_app


@pytest.fixture(autouse=True)
def _fresh_settings():
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def test_docs_disabled_by_default():
    client = TestClient(create_app())

    assert client.get("/api/docs").status_code == 404
    assert client.get("/api/openapi.json").status_code == 404


def test_docs_enabled_by_setting(monkeypatch):
    monkeypatch.setenv("VELUM_ENABLE_DOCS", "true")

    client = TestClient(create_app())

    assert client.get("/api/docs").status_code == 200
