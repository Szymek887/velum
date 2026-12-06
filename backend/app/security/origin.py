"""Ochrona przed CSRF: żądania zmieniające stan z obcego źródła są odrzucane.

Przeglądarka zawsze dołącza nagłówek ``Origin`` do żądań ``POST``/``PUT``/``PATCH``/``DELETE``
wysyłanych z innej witryny, więc wystarczy porównać go z adresem aplikacji. Brak nagłówka
oznacza klienta spoza przeglądarki (np. ``curl``) i jest dozwolony. Uzupełnia ciasteczko
sesji z ``SameSite=Strict``.
"""

import json

from starlette.types import ASGIApp, Receive, Scope, Send

STATE_CHANGING_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
FORBIDDEN_BODY = json.dumps({"detail": "Niedozwolone źródło żądania"}).encode()


def _is_api(path: str) -> bool:
    return path == "/api" or path.startswith("/api/")


class OriginCheckMiddleware:
    def __init__(self, app: ASGIApp, allowed_origin: str) -> None:
        self.app = app
        self.allowed_origin = allowed_origin

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if (
            scope["type"] == "http"
            and scope["method"] in STATE_CHANGING_METHODS
            and _is_api(scope["path"])
        ):
            origins = [value for name, value in scope["headers"] if name == b"origin"]
            if origins and any(o.decode("latin-1") != self.allowed_origin for o in origins):
                await send(
                    {
                        "type": "http.response.start",
                        "status": 403,
                        "headers": [
                            (b"content-type", b"application/json"),
                            (b"content-length", str(len(FORBIDDEN_BODY)).encode()),
                        ],
                    }
                )
                await send({"type": "http.response.body", "body": FORBIDDEN_BODY})
                return
        await self.app(scope, receive, send)
