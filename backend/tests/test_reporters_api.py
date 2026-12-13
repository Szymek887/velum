import base64
import hashlib
import io
import os
import tempfile
import wave

import numpy as np
import pytest
from sqlalchemy import select

from app.api.reporters import get_photo_embedder, get_voice_embedder
from app.config import get_settings
from app.models import AuditLog, ReporterProfile, Role
from tests.factories import log_in, make_user
from velum_engine.testing import make_media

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


SPEECH_S: dict[str, float | None] = {"value": 45.0}


def _embed_voice(mono: np.ndarray) -> tuple[np.ndarray, float]:
    if SPEECH_S["value"] is None:
        raise ValueError("próbka głosu nie zawiera fragmentu mowy dłuższego niż 1,5 s")
    v = np.random.default_rng(len(mono)).normal(size=192).astype(np.float32)
    return v / np.linalg.norm(v), SPEECH_S["value"]


def _wav(seconds: float = 2.0, rate: int = 16_000, seed: int = 0) -> bytes:
    samples = np.random.default_rng(seed).integers(-3000, 3000, int(seconds * rate), np.int16)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(rate)
        out.writeframes(samples.tobytes())
    return buf.getvalue()


@pytest.fixture(autouse=True)
def embedder(client):
    SPEECH_S["value"] = 45.0
    client.app.dependency_overrides[get_photo_embedder] = lambda: _embed
    client.app.dependency_overrides[get_voice_embedder] = lambda: _embed_voice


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


def _voice_body(data: bytes, *photos: bytes) -> dict:
    return {**_body(*(photos or PHOTOS)), "voice": _b64(data)}


def test_create_with_voice(client, db, admin):
    # T-28: profil z trzema zdjęciami i próbką głosu.
    sample = _wav()

    response = client.post("/api/reporters", json=_voice_body(sample))

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["has_voice"] is True
    db.expire_all()
    profile = db.get(ReporterProfile, body["id"])
    assert profile.voice_enc[:1] == b"\x02" and sample[100:164] not in profile.voice_enc
    (entry,) = _audit(db, "reporter.voice_set")
    assert entry.details == {"speech_s": 45} and entry.object_id == str(body["id"])
    assert "Anna" not in str(entry.details)


def test_voice_not_written_to_disk(client, admin):
    roots = [str(get_settings().data_dir), tempfile.gettempdir()]
    before = [_files(r) for r in roots]
    sample = _wav(20.0, seed=5)

    assert client.post("/api/reporters", json=_voice_body(sample)).status_code == 201

    assert [_files(r) - b for r, b in zip(roots, before, strict=True)] == [set(), set()]
    # Treść przeszukujemy w katalogu danych; w katalogu tymczasowym systemu wystarcza brak
    # nowych plików (cudze pliki bywają tam zablokowane przez inne programy).
    for path in _files(str(get_settings().data_dir)):
        with open(path, "rb") as f:
            assert sample[1000:1064] not in f.read()


def test_voice_too_short(client, db, admin):
    SPEECH_S["value"] = 20.0

    response = client.post("/api/reporters", json=_voice_body(_wav()))

    assert response.status_code == 422
    assert response.json()["detail"] == "Próbka głosu musi zawierać co najmniej 30 s mowy"
    assert db.scalars(select(ReporterProfile)).first() is None


def test_voice_without_speech_fragment(client, db, admin):
    SPEECH_S["value"] = None  # embedder: brak fragmentu mowy dłuższego niż 1,5 s

    response = client.post("/api/reporters", json=_voice_body(_wav()))

    assert response.status_code == 422
    assert response.json()["detail"] == "Próbka głosu musi zawierać co najmniej 30 s mowy"
    assert db.scalars(select(ReporterProfile)).first() is None


def test_voice_empty_recording_unsupported(client, admin):
    response = client.post("/api/reporters", json=_voice_body(_wav(0.0)))

    assert response.status_code == 422
    assert response.json()["detail"] == "Nieobsługiwany format próbki głosu (WAV, MP3, M4A)"


@pytest.mark.parametrize(
    ("kwargs", "name"),
    [
        ({"fmt": "mp3", "video": None, "audio": "libmp3lame"}, "mp3"),
        ({"fmt": "mp4", "video": None, "audio": "aac"}, "m4a"),
    ],
)
def test_voice_formats_accepted(client, admin, kwargs, name):
    buf = io.BytesIO()
    make_media(buf, **kwargs)

    response = client.post("/api/reporters", json=_voice_body(buf.getvalue()))

    assert response.status_code == 201, (name, response.text)


@pytest.mark.parametrize("data", [b"to nie jest dzwiek", b"", b"RIFF" + b"\x00" * 64])
def test_voice_unsupported_format(client, db, admin, data):
    response = client.post("/api/reporters", json=_voice_body(data))

    assert response.status_code == 422
    assert response.json()["detail"] == "Nieobsługiwany format próbki głosu (WAV, MP3, M4A)"
    assert db.scalars(select(ReporterProfile)).first() is None


def test_voice_video_without_audio_unsupported(client, admin):
    buf = io.BytesIO()
    make_media(buf, audio=None)

    response = client.post("/api/reporters", json=_voice_body(buf.getvalue()))

    assert response.status_code == 422
    assert response.json()["detail"] == "Nieobsługiwany format próbki głosu (WAV, MP3, M4A)"


def test_voice_too_large(client, admin, monkeypatch):
    import app.api.reporters as api

    monkeypatch.setattr(api, "MAX_VOICE_BYTES", 1000)
    monkeypatch.setattr(api, "MAX_VOICE_B64", 4 * ((1000 + 2) // 3))

    response = client.post("/api/reporters", json=_voice_body(_wav()))

    assert response.status_code == 422
    assert response.json()["detail"] == "Próbka głosu jest za duża (maks. 20 MB)"


def test_voice_too_long(client, admin, monkeypatch):
    import app.api.reporters as api

    monkeypatch.setattr(api, "MAX_VOICE_SECONDS", 1)

    response = client.post("/api/reporters", json=_voice_body(_wav(3.0)))

    assert response.status_code == 422
    assert response.json()["detail"] == "Próbka głosu jest za długa (maks. 10 min)"


def test_voice_too_long_without_duration_in_header(client, admin, monkeypatch):
    import app.api.reporters as api

    monkeypatch.setattr(api, "MAX_VOICE_SECONDS", 1)
    monkeypatch.setattr(api, "_header_seconds", lambda container: None)

    response = client.post("/api/reporters", json=_voice_body(_wav(3.0)))

    assert response.status_code == 422
    assert response.json()["detail"] == "Próbka głosu jest za długa (maks. 10 min)"


def test_voice_invalid_base64(client, admin):
    body = {**_body(*PHOTOS), "voice": "to nie jest base64!"}
    response = client.post("/api/reporters", json=body)
    assert response.status_code == 422
    assert response.json()["detail"] == "Próbka głosu nie jest poprawnie zakodowana (base64)"


def _create_plain(client) -> int:
    return client.post("/api/reporters", json=_body(*PHOTOS)).json()["id"]


def test_put_voice_sets_and_replaces_sample(client, db, admin):
    profile_id = _create_plain(client)

    first = client.put(f"/api/reporters/{profile_id}/voice", json={"voice": _b64(_wav(2.0))})
    db.expire_all()
    before = db.get(ReporterProfile, profile_id).voice_enc
    second = client.put(f"/api/reporters/{profile_id}/voice", json={"voice": _b64(_wav(3.0))})

    assert first.status_code == 200, first.text
    assert first.json() == {
        "id": profile_id,
        "name": "Anna Reporterka",
        "has_voice": True,
        "photo_count": 3,
        "created_at": first.json()["created_at"],
    }
    assert second.status_code == 200
    db.expire_all()
    assert db.get(ReporterProfile, profile_id).voice_enc != before
    assert len(_audit(db, "reporter.voice_set")) == 2


def test_put_voice_too_short_keeps_profile(client, db, admin):
    profile_id = _create_plain(client)
    SPEECH_S["value"] = 10.0

    response = client.put(f"/api/reporters/{profile_id}/voice", json={"voice": _b64(_wav())})

    assert response.status_code == 422
    db.expire_all()
    assert db.get(ReporterProfile, profile_id).voice_enc is None


def test_put_voice_unknown_profile(client, admin):
    response = client.put("/api/reporters/999/voice", json={"voice": _b64(_wav())})
    assert response.status_code == 404
    assert response.json()["detail"] == "Nie ma takiego profilu"


@pytest.mark.parametrize("role", [Role.OPERATOR, Role.REDAKTOR])
def test_put_voice_requires_admin(client, db, role):
    make_user(db, login="ktos", role=role)
    assert log_in(client, "ktos").status_code == 200

    # Treść jest śmieciem: 403 (a nie 422) dowodzi, że nie została wczytana.
    assert client.put("/api/reporters/1/voice", **GARBAGE).status_code == 403


def test_put_voice_anonymous_rejected(client):
    assert client.put("/api/reporters/1/voice", **GARBAGE).status_code == 401


def test_put_voice_body_over_limit_rejected(client, admin, monkeypatch):
    import app.api.reporters as api

    monkeypatch.setattr(api, "MAX_VOICE_BODY_BYTES", 1000)
    profile_id = _create_plain(client)

    response = client.put(f"/api/reporters/{profile_id}/voice", json={"voice": "A" * 2000})

    assert response.status_code == 413


def test_largest_allowed_profile_with_voice_fits_body_limit():
    import json

    import app.api.reporters as api

    photos = [_b64(b"\xff" * api.MAX_PHOTO_BYTES)] * 10
    voice = _b64(b"\xff" * api.MAX_VOICE_BYTES)
    body = json.dumps({"name": "x" * 128, "photos": photos, "voice": voice}).encode()
    assert len(body) <= api.MAX_BODY_BYTES
    assert len(json.dumps({"voice": voice}).encode()) <= api.MAX_VOICE_BODY_BYTES


def test_mp3_job_accepts_profile_with_voice(client, db, admin):
    # T-23: MP3 wymaga profilu z próbką głosu (WF-09); tu profil z próbką założony przez API.
    # Profile zakłada administrator, a plik i zadanie operator (administrator nie wysyła
    # plików). Utworzenie zadania przenosi wysłany plik, więc każde zadanie ma własny plik.
    from app.api.jobs import get_enqueue
    from tests.test_jobs_api import _bytes, _create, _upload

    client.app.dependency_overrides[get_enqueue] = lambda: lambda job_id, attempt: None
    with_voice = client.post("/api/reporters", json=_voice_body(_wav())).json()["id"]
    without_voice = _create_plain(client)
    make_user(db, login="operator", role=Role.OPERATOR)
    assert log_in(client, "operator").status_code == 200
    mp3 = _bytes(fmt="mp3", video=None, audio="libmp3lame")
    first = _upload(client, mp3, "audio.mp3")
    second = _upload(client, mp3, "audio2.mp3")

    accepted = _create(client, [first], reporter_ids=[with_voice])
    rejected = _create(client, [second], reporter_ids=[without_voice])

    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["results"][0]["job_id"] is not None
    assert accepted.json()["results"][0]["error"] is None
    assert rejected.json()["results"][0]["job_id"] is None
    assert rejected.json()["results"][0]["error"] == "Profil reportera bez próbki głosu"


def test_photo_only_profile_does_not_load_voice_model(client, db, admin, monkeypatch):
    import app.api.reporters as api

    def fail():
        raise AssertionError("model głosu nie jest potrzebny bez próbki")

    client.app.dependency_overrides.pop(get_voice_embedder)
    monkeypatch.setattr(api, "_voice_embedder", fail)

    response = client.post("/api/reporters", json=_body(*PHOTOS))

    assert response.status_code == 201, response.text
    assert response.json()["has_voice"] is False
