"""Sesje po stronie serwera w Redis (WF-04).

Przeglądarka dostaje losowy token w ciasteczku; w Redis zapisywany jest tylko jego skrót SHA-256.
"""

import hashlib
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum

from redis import Redis

from app import clock

COOKIE_NAME = "velum_session"
IDLE_TIMEOUT = timedelta(minutes=30)
PARTIAL_TIMEOUT = timedelta(minutes=5)
# Jak długo pamiętany jest znacznik zdarzenia sesji (np. otwarcie przeglądu zadania).
MARK_TTL = timedelta(hours=12)


class Stage(StrEnum):
    TOTP = "totp"  # hasło poprawne, czeka na kod TOTP
    SETUP = "setup"  # pierwsze logowanie: zmiana hasła lub konfiguracja TOTP
    FULL = "full"


@dataclass(frozen=True)
class SessionData:
    user_id: int
    stage: Stage
    created_at: datetime
    last_seen: datetime


def _timeout(stage: Stage) -> timedelta:
    return IDLE_TIMEOUT if stage == Stage.FULL else PARTIAL_TIMEOUT


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _session_key(digest: str) -> str:
    return f"session:{digest}"


def _user_key(user_id: int) -> str:
    return f"user_sessions:{user_id}"


class SessionStore:
    def __init__(self, redis: Redis) -> None:
        self._redis = redis

    def create(self, user_id: int, stage: Stage) -> str:
        token = secrets.token_urlsafe(32)
        digest = _digest(token)
        now = clock.utcnow().isoformat()
        timeout_s = int(_timeout(stage).total_seconds())
        pipe = self._redis.pipeline()
        pipe.hset(
            _session_key(digest),
            mapping={"user_id": user_id, "stage": stage.value, "created_at": now, "last_seen": now},
        )
        pipe.expire(_session_key(digest), timeout_s)
        pipe.sadd(_user_key(user_id), digest)
        pipe.expire(_user_key(user_id), int(IDLE_TIMEOUT.total_seconds()))
        pipe.execute()
        return token

    def get(self, token: str) -> SessionData | None:
        digest = _digest(token)
        raw = self._redis.hgetall(_session_key(digest))
        if not raw:
            return None
        data = {k.decode(): v.decode() for k, v in raw.items()}
        if not {"user_id", "stage", "created_at", "last_seen"} <= data.keys():
            # Klucz odtworzony przez odświeżenie last_seen po równoległym destroy().
            self._redis.delete(_session_key(digest))
            return None
        session = SessionData(
            user_id=int(data["user_id"]),
            stage=Stage(data["stage"]),
            created_at=datetime.fromisoformat(data["created_at"]),
            last_seen=datetime.fromisoformat(data["last_seen"]),
        )
        now = clock.utcnow()
        timeout = _timeout(session.stage)
        if now - session.last_seen > timeout:
            self._delete(digest, session.user_id)
            return None
        pipe = self._redis.pipeline()
        pipe.hset(_session_key(digest), "last_seen", now.isoformat())
        pipe.expire(_session_key(digest), int(timeout.total_seconds()))
        pipe.expire(_user_key(session.user_id), int(IDLE_TIMEOUT.total_seconds()))
        pipe.execute()
        return SessionData(session.user_id, session.stage, session.created_at, now)

    def first_time(self, token: str, marker: str) -> bool:
        """``True`` tylko przy pierwszym wywołaniu z danym znacznikiem w tej sesji."""
        key = f"session_mark:{_digest(token)}:{marker}"
        return bool(self._redis.set(key, 1, nx=True, ex=int(MARK_TTL.total_seconds())))

    def destroy(self, token: str) -> None:
        digest = _digest(token)
        user_id = self._redis.hget(_session_key(digest), "user_id")
        if user_id is not None:
            self._delete(digest, int(user_id))

    def destroy_all_for_user(self, user_id: int) -> None:
        digests = [d.decode() for d in self._redis.smembers(_user_key(user_id))]
        pipe = self._redis.pipeline()
        for digest in digests:
            pipe.delete(_session_key(digest))
        pipe.delete(_user_key(user_id))
        pipe.execute()

    def _delete(self, digest: str, user_id: int) -> None:
        pipe = self._redis.pipeline()
        pipe.delete(_session_key(digest))
        pipe.srem(_user_key(user_id), digest)
        pipe.execute()
