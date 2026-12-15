"""Punkt wejścia aplikacji FastAPI."""

from fastapi import FastAPI
from fastapi.responses import JSONResponse

from app.api import audit, auth, jobs, reporters, review, settings, uploads, users
from app.config import get_settings
from app.health import check_database, check_redis
from app.security.origin import OriginCheckMiddleware


def create_app() -> FastAPI:
    # Dokumentacja API tylko na żądanie (VELUM_ENABLE_DOCS=true), nie w produkcji.
    config = get_settings()
    docs = config.enable_docs
    app = FastAPI(
        title="Velum",
        docs_url="/api/docs" if docs else None,
        redoc_url=None,
        openapi_url="/api/openapi.json" if docs else None,
    )
    # Ochrona przed CSRF: zmiany stanu tylko z adresu aplikacji.
    app.add_middleware(OriginCheckMiddleware, allowed_origin=config.public_origin)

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
    app.include_router(uploads.router)
    app.include_router(jobs.router)
    app.include_router(reporters.router)
    app.include_router(review.router)

    return app


app = create_app()
