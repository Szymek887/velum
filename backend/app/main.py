"""Punkt wejścia aplikacji FastAPI."""

from fastapi import FastAPI
from fastapi.responses import JSONResponse

from app.api import audit, auth, settings, users
from app.config import get_settings
from app.health import check_database, check_redis


def create_app() -> FastAPI:
    # Dokumentacja API tylko na żądanie (VELUM_ENABLE_DOCS=true), nie w produkcji.
    docs = get_settings().enable_docs
    app = FastAPI(
        title="Velum",
        docs_url="/api/docs" if docs else None,
        redoc_url=None,
        openapi_url="/api/openapi.json" if docs else None,
    )

    @app.get("/api/health")
    def liveness() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/api/health/ready")
    def readiness() -> JSONResponse:
        settings = get_settings()
        database = check_database(settings.database_url)
        redis_ok = check_redis(settings.redis_url)
        healthy = database and redis_ok
        return JSONResponse(
            status_code=200 if healthy else 503,
            content={
                "status": "ok" if healthy else "error",
                "database": database,
                "redis": redis_ok,
            },
        )

    app.include_router(auth.router)
    app.include_router(users.router)
    app.include_router(audit.router)
    app.include_router(settings.router)

    return app


app = create_app()
