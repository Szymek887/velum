"""Zależności FastAPI: sesja, zalogowany użytkownik i kontrola ról (WF-02, NF-12)."""

from collections.abc import Callable
from functools import lru_cache
from typing import Annotated

from fastapi import Depends, HTTPException, Request, status
from redis import Redis
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_db
from app.models import Role, User
from app.sessions import COOKIE_NAME, SessionData, SessionStore, Stage

NOT_AUTHENTICATED = "Wymagane zalogowanie"
FORBIDDEN = "Brak uprawnień"


@lru_cache
def _redis() -> Redis:
    return Redis.from_url(get_settings().redis_url)


def get_session_store() -> SessionStore:
    return SessionStore(_redis())


def client_ip(request: Request) -> str | None:
    return request.client.host if request.client else None


def current_session(
    request: Request, store: Annotated[SessionStore, Depends(get_session_store)]
) -> tuple[str, SessionData]:
    token = request.cookies.get(COOKIE_NAME)
    session = store.get(token) if token else None
    if token is None or session is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, NOT_AUTHENTICATED)
    return token, session


def current_user(
    auth: Annotated[tuple[str, SessionData], Depends(current_session)],
    db: Annotated[Session, Depends(get_db)],
    store: Annotated[SessionStore, Depends(get_session_store)],
) -> User:
    token, session = auth
    if session.stage != Stage.FULL:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, NOT_AUTHENTICATED)
    # Użytkownik wczytywany przy każdym żądaniu: blokada konta działa natychmiast.
    user = db.get(User, session.user_id)
    if user is None or not user.active:
        store.destroy(token)
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, NOT_AUTHENTICATED)
    return user


def require_roles(*roles: Role) -> Callable[..., User]:
    def dependency(user: Annotated[User, Depends(current_user)]) -> User:
        if user.role not in roles:
            raise HTTPException(status.HTTP_403_FORBIDDEN, FORBIDDEN)
        return user

    return dependency
