import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.security.origin import OriginCheckMiddleware

OWN = "https://localhost"


@pytest.fixture
def api() -> TestClient:
    application = FastAPI()
    application.add_middleware(OriginCheckMiddleware, allowed_origin=OWN)

    @application.api_route("/api/zasob", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
    def resource() -> dict[str, str]:
        return {"status": "ok"}

    @application.post("/poza-api")
    def outside() -> dict[str, str]:
        return {"status": "ok"}

    return TestClient(application, base_url="https://testserver")


@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE"])
def test_state_change_from_foreign_origin_is_rejected(api, method):
    response = api.request(method, "/api/zasob", headers={"Origin": "https://evil.example"})

    assert response.status_code == 403
    assert response.json() == {"detail": "Niedozwolone źródło żądania"}


def test_null_origin_is_rejected(api):
    response = api.post("/api/zasob", headers={"Origin": "null"})

    assert response.status_code == 403


@pytest.mark.parametrize(
    "origin", ["https://localhost.evil.example", "http://localhost", "https://localhost:8443"]
)
def test_similar_origin_is_rejected(api, origin):
    assert api.post("/api/zasob", headers={"Origin": origin}).status_code == 403


def test_post_from_own_origin_is_allowed(api):
    response = api.post("/api/zasob", headers={"Origin": OWN})

    assert response.status_code == 200


def test_post_without_origin_is_allowed(api):
    assert api.post("/api/zasob").status_code == 200


def test_get_from_foreign_origin_is_not_blocked(api):
    response = api.get("/api/zasob", headers={"Origin": "https://evil.example"})

    assert response.status_code == 200


def test_paths_outside_api_are_not_checked(api):
    response = api.post("/poza-api", headers={"Origin": "https://evil.example"})

    assert response.status_code == 200


def test_application_rejects_foreign_origin_on_logout(client):
    response = client.post("/api/auth/logout", headers={"Origin": "https://evil.example"})

    assert response.status_code == 403


def test_application_allows_configured_origin(client):
    response = client.post("/api/auth/logout", headers={"Origin": OWN})

    assert response.status_code != 403
