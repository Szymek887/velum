import io
import os
import random

import pytest
from sqlalchemy import select

from app.models import AuditLog, Role
from tests.factories import log_in, make_user
from velum_engine.testing import make_media

MiB = 1024 * 1024


@pytest.fixture
def operator(client, db):
    user = make_user(db, login="operator", role=Role.OPERATOR)
    assert log_in(client, "operator").status_code == 200
    return user


def _media() -> bytes:
    buf = io.BytesIO()
    make_media(buf)
    return buf.getvalue()


def _put(client, upload_id, offset: int, data: bytes):
    return client.put(
        f"/api/uploads/{upload_id}",
        content=data,
        headers={"Upload-Offset": str(offset), "Content-Type": "application/octet-stream"},
    )


def test_upload_flow_with_resume(client, db, operator):
    data = random.Random(7).randbytes(MiB) + _media()  # stałe śmieci: wynik probe powtarzalny
    created = client.post("/api/uploads", json={"filename": "wywiad.mp4", "size": len(data)})
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["chunk_bytes"] == 8 * MiB and body["received"] == 0
    upload_id = body["id"]

    assert _put(client, upload_id, 0, data[:MiB]).json() == {"received": MiB}
    status = client.get(f"/api/uploads/{upload_id}").json()
    assert status["received"] == MiB and status["complete"] is False
    assert _put(client, upload_id, MiB, data[MiB:]).json() == {"received": len(data)}

    # Losowy 1 MiB na początku psuje plik: odrzucenie z komunikatem, nie błąd serwera.
    response = client.post(f"/api/uploads/{upload_id}/complete")
    assert response.status_code == 422
    assert "uszkodzony" in response.json()["detail"]
    entry = db.scalars(select(AuditLog).where(AuditLog.action == "upload.created")).one()
    assert entry.details == {"size": len(data)}


def test_complete_valid_file_returns_media(client, operator):
    data = _media()
    upload_id = client.post("/api/uploads", json={"filename": "w.mp4", "size": len(data)}).json()[
        "id"
    ]
    _put(client, upload_id, 0, data)

    response = client.post(f"/api/uploads/{upload_id}/complete")

    assert response.status_code == 200
    media = response.json()["media"]
    assert media["container"] == "mp4" and media["width"] == 1280
    assert client.get(f"/api/uploads/{upload_id}").json()["complete"] is True


def test_wrong_offset_returns_409(client, operator):
    upload_id = client.post("/api/uploads", json={"filename": "w.mp4", "size": 2 * MiB}).json()[
        "id"
    ]
    assert _put(client, upload_id, MiB, os.urandom(MiB)).status_code == 409


def test_missing_offset_header_returns_422(client, operator):
    upload_id = client.post("/api/uploads", json={"filename": "w.mp4", "size": 10}).json()["id"]
    response = client.put(f"/api/uploads/{upload_id}", content=b"x" * 10)
    assert response.status_code == 422


def test_other_user_cannot_touch_upload(client, db, operator):
    upload_id = client.post("/api/uploads", json={"filename": "w.mp4", "size": 10}).json()["id"]
    make_user(db, login="inny", role=Role.REDAKTOR)
    assert log_in(client, "inny").status_code == 200

    assert client.get(f"/api/uploads/{upload_id}").status_code == 404
    assert _put(client, upload_id, 0, b"x" * 10).status_code == 404
    assert client.delete(f"/api/uploads/{upload_id}").status_code == 404


def test_iod_cannot_upload(client, db):
    make_user(db, login="iod", role=Role.IOD)
    assert log_in(client, "iod").status_code == 200
    assert client.post("/api/uploads", json={"filename": "w.mp4", "size": 10}).status_code == 403


def test_chunk_too_large(client, operator):
    upload_id = client.post("/api/uploads", json={"filename": "w.mp4", "size": 20 * MiB}).json()[
        "id"
    ]
    assert _put(client, upload_id, 0, os.urandom(9 * MiB)).status_code == 413


def test_extension_rejected_before_upload(client, operator):
    response = client.post("/api/uploads", json={"filename": "nagranie.avi", "size": 10})
    assert response.status_code == 422
    assert "MP4, MOV, MP3" in response.json()["detail"]


def test_delete_upload(client, db, operator):
    upload_id = client.post("/api/uploads", json={"filename": "w.mp4", "size": 10}).json()["id"]
    assert client.delete(f"/api/uploads/{upload_id}").status_code == 204
    assert client.get(f"/api/uploads/{upload_id}").status_code == 404
    entry = db.scalars(select(AuditLog).where(AuditLog.action == "upload.deleted")).one()
    assert (entry.object_id, entry.user_id) == (upload_id, operator.id)
    assert entry.details == {"reason": "user"}


def test_anonymous_rejected(client):
    assert client.post("/api/uploads", json={"filename": "w.mp4", "size": 10}).status_code == 401
