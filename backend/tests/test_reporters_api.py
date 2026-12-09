import base64
import hashlib
import os
import tempfile

import numpy as np
import pytest
from sqlalchemy import select

from app.api.reporters import get_photo_embedder
from app.config import get_settings
from app.models import AuditLog, ReporterProfile, Role
from tests.factories import log_in, make_user

MB = 1024 * 1024
TWO_FACES = b"dwie-twarze"


def _embed(image: bytes) -> np.ndarray:
    if image == TWO_FACES:
        raise ValueError("Na zdjęciu musi być dokładnie jedna twarz")
    seed = int.from_bytes(hashlib.sha256(image).digest()[:4], "big")
    v = np.random.default_rng(seed).normal(size=512).astype(np.float32)
    return v / np.linalg.norm(v)


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


def _body(*photos: bytes, name: str = "Anna Reporterka") -> dict:
    return {"name": name, "photos": [_b64(p) for p in photos]}


PHOTOS = (b"zdjecie-1", b"zdjecie-2", b"zdjecie-3")


@pytest.fixture(autouse=True)
def embedder(client):
    client.app.dependency_overrides[get_photo_embedder] = lambda: _embed


@pytest.fixture
def admin(db, client):
    user = make_user(db, login="admin", role=Role.ADMIN)
    assert log_in(client, "admin").status_code == 200
    return user


def _audit(db, action):
    return list(db.scalars(select(AuditLog).where(AuditLog.action == action)))


def test_admin_creates_profile(client, db, admin):
    response = client.post("/api/reporters", json=_body(*PHOTOS))

    assert response.status_code == 201, response.text
    body = response.json()
    assert (body["name"], body["photo_count"], body["has_voice"]) == ("Anna Reporterka", 3, False)
    profile = db.get(ReporterProfile, body["id"])
    assert profile.photo_count == 3 and profile.created_by == admin.id
    (entry,) = _audit(db, "reporter.created")
    assert entry.details == {"photos": 3}
    assert "Anna" not in str(entry.details)


def test_two_photos_rejected(client, db, admin):
    response = client.post("/api/reporters", json=_body(*PHOTOS[:2]))

    assert response.status_code == 422
    assert response.json()["detail"] == "Profil wymaga co najmniej 3 zdjęć twarzy"
    assert db.scalars(select(ReporterProfile)).first() is None


def test_eleven_photos_rejected(client, admin):
    photos = [f"z{i}".encode() for i in range(11)]
    response = client.post("/api/reporters", json=_body(*photos))
    assert response.status_code == 422
    assert response.json()["detail"] == "Profil może mieć najwyżej 10 zdjęć"


def test_photo_with_two_faces_rejected(client, db, admin):
    response = client.post("/api/reporters", json=_body(PHOTOS[0], TWO_FACES, PHOTOS[2]))

    assert response.status_code == 422
    assert response.json()["detail"] == "Zdjęcie 2: na zdjęciu musi być dokładnie jedna twarz"
    assert db.scalars(select(ReporterProfile)).first() is None


def test_oversized_photo_rejected(client, admin):
    big = b"x" * (5 * MB + 1)
    response = client.post("/api/reporters", json=_body(PHOTOS[0], PHOTOS[1], big))
    assert response.status_code == 422
    assert response.json()["detail"] == "Zdjęcie 3 jest większe niż 5 MB"


def test_invalid_base64_rejected(client, admin):
    body = _body(*PHOTOS)
    body["photos"][0] = "to nie jest base64!"
    response = client.post("/api/reporters", json=body)
    assert response.status_code == 422
    assert response.json()["detail"] == "Zdjęcie 1 nie jest poprawnie zakodowane (base64)"


def test_blank_name_rejected(client, admin):
    assert client.post("/api/reporters", json=_body(*PHOTOS, name="  ")).status_code == 422


@pytest.mark.parametrize("role", [Role.OPERATOR, Role.REDAKTOR])
def test_non_admin_cannot_create_or_delete(client, db, role):
    make_user(db, login="ktos", role=role)
    assert log_in(client, "ktos").status_code == 200
    assert client.post("/api/reporters", json=_body(*PHOTOS)).status_code == 403
    assert client.delete("/api/reporters/1").status_code == 403


def test_operator_lists_profiles(client, db, admin):
    created = client.post("/api/reporters", json=_body(*PHOTOS)).json()
    make_user(db, login="operator", role=Role.OPERATOR)
    assert log_in(client, "operator").status_code == 200

    response = client.get("/api/reporters")

    assert response.status_code == 200
    assert response.json() == [
        {
            "id": created["id"],
            "name": "Anna Reporterka",
            "has_voice": False,
            "photo_count": 3,
            "created_at": created["created_at"],
        }
    ]


def test_delete_profile(client, db, admin):
    created = client.post("/api/reporters", json=_body(*PHOTOS)).json()

    response = client.delete(f"/api/reporters/{created['id']}")

    assert response.status_code == 204
    db.expire_all()
    assert db.get(ReporterProfile, created["id"]) is None
    assert len(_audit(db, "reporter.deleted")) == 1
    missing = client.delete(f"/api/reporters/{created['id']}")
    assert missing.status_code == 404
    assert missing.json()["detail"] == "Nie ma takiego profilu"


def _files(root) -> set[str]:
    if not os.path.isdir(root):
        return set()
    return {os.path.join(d, f) for d, _, names in os.walk(root) for f in names}


def test_photos_not_written_to_disk(client, admin):
    # WF-42: zdjęcia są usuwane po wyliczeniu wektorów — tu w ogóle nie trafiają na dysk.
    roots = [str(get_settings().data_dir), tempfile.gettempdir()]
    before = [_files(r) for r in roots]
    photos = [os.urandom(2 * MB) for _ in range(3)]

    assert client.post("/api/reporters", json=_body(*photos)).status_code == 201

    assert [_files(r) - b for r, b in zip(roots, before, strict=True)] == [set(), set()]


GARBAGE = {"content": b"{to nie jest json", "headers": {"Content-Type": "application/json"}}


def test_anonymous_request_rejected_before_body_is_read(client):
    # Uprawnienia są sprawdzane przed wczytaniem treści: anonimowy klient nie może kazać
    # serwerowi trzymać w pamięci kilkudziesięciu MB JSON-a.
    assert client.post("/api/reporters", **GARBAGE).status_code == 401


def test_non_admin_rejected_before_body_is_read(client, db):
    make_user(db, login="operator", role=Role.OPERATOR)
    assert log_in(client, "operator").status_code == 200

    assert client.post("/api/reporters", **GARBAGE).status_code == 403


def test_invalid_json_from_admin_rejected(client, admin):
    assert client.post("/api/reporters", **GARBAGE).status_code == 422


def test_body_over_limit_rejected(client, admin, monkeypatch):
    import app.api.reporters as api

    monkeypatch.setattr(api, "MAX_BODY_BYTES", 1000)

    response = client.post("/api/reporters", json=_body(b"x" * 2000, *PHOTOS))

    assert response.status_code == 413


def test_largest_allowed_profile_fits_body_limit():
    import json

    import app.api.reporters as api

    photos = [_b64(b"\xff" * api.MAX_PHOTO_BYTES)] * 10
    body = json.dumps({"name": "x" * 128, "photos": photos}).encode()
    assert len(body) <= api.MAX_BODY_BYTES
