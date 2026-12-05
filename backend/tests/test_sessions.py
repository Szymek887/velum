from datetime import timedelta

from app.sessions import SessionStore, Stage


def test_get_returns_created_session(redis_client, frozen_clock):
    store = SessionStore(redis_client)
    token = store.create(7, Stage.FULL)

    session = store.get(token)

    assert session is not None
    assert session.user_id == 7
    assert session.stage == Stage.FULL
    assert session.created_at == frozen_clock.now


def test_unknown_token_returns_none(redis_client):
    assert SessionStore(redis_client).get("nieistniejacy") is None


def test_full_session_expires_after_30_minutes_idle(redis_client, frozen_clock):
    store = SessionStore(redis_client)
    token = store.create(7, Stage.FULL)

    frozen_clock.advance(timedelta(minutes=29))
    assert store.get(token) is not None

    frozen_clock.advance(timedelta(minutes=30, seconds=1))
    assert store.get(token) is None


def test_activity_extends_full_session(redis_client, frozen_clock):
    store = SessionStore(redis_client)
    token = store.create(7, Stage.FULL)

    for _ in range(6):
        frozen_clock.advance(timedelta(minutes=20))
        assert store.get(token) is not None


def test_partial_session_expires_after_5_minutes(redis_client, frozen_clock):
    store = SessionStore(redis_client)
    totp_token = store.create(7, Stage.TOTP)
    setup_token = store.create(8, Stage.SETUP)

    frozen_clock.advance(timedelta(minutes=5, seconds=1))

    assert store.get(totp_token) is None
    assert store.get(setup_token) is None


def test_destroy_removes_session(redis_client):
    store = SessionStore(redis_client)
    token = store.create(7, Stage.FULL)

    store.destroy(token)

    assert store.get(token) is None


def test_destroy_all_for_user_removes_every_session(redis_client):
    store = SessionStore(redis_client)
    first = store.create(7, Stage.FULL)
    second = store.create(7, Stage.TOTP)
    other = store.create(8, Stage.FULL)

    store.destroy_all_for_user(7)

    assert store.get(first) is None
    assert store.get(second) is None
    assert store.get(other) is not None


def test_redis_stores_only_token_hash(redis_client):
    token = SessionStore(redis_client).create(7, Stage.FULL)

    for key in redis_client.scan_iter():
        assert token.encode() not in key
        if redis_client.type(key) == b"hash":
            assert all(token.encode() not in v for v in redis_client.hgetall(key).values())
        else:
            assert all(token.encode() not in m for m in redis_client.smembers(key))


def test_incomplete_session_hash_is_treated_as_missing(redis_client):
    import hashlib

    store = SessionStore(redis_client)
    token = store.create(7, Stage.FULL)
    key = f"session:{hashlib.sha256(token.encode()).hexdigest()}"
    # Wyścig: destroy() usunął sesję, a odświeżenie last_seen odtworzyło klucz bez reszty pól.
    redis_client.delete(key)
    redis_client.hset(key, "last_seen", "2026-12-05T12:00:00+00:00")

    assert store.get(token) is None
    assert not redis_client.exists(key)
