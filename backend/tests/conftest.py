import base64
import os
import tempfile
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

# Moduły aplikacji (np. app.worker) czytają konfigurację przy imporcie.
os.environ.setdefault("VELUM_DATABASE_URL", "postgresql+psycopg://velum:velum@127.0.0.1:5432/velum")
os.environ.setdefault("VELUM_REDIS_URL", "redis://127.0.0.1:6379/0")

# Klucz główny i katalog danych w katalogu tymczasowym, poza repozytorium.
_TEST_DIR = Path(tempfile.mkdtemp(prefix="velum-test-"))
_MASTER_KEY_FILE = _TEST_DIR / "master.key"
_MASTER_KEY_FILE.write_text(base64.b64encode(b"testowy-klucz-glowny-32-bajty-12").decode())
os.environ.setdefault("VELUM_MASTER_KEY_FILE", str(_MASTER_KEY_FILE))
os.environ.setdefault("VELUM_DATA_DIR", str(_TEST_DIR / "data"))

import redis as redis_lib  # noqa: E402
import sqlalchemy  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

import app.clock  # noqa: E402
import app.models  # noqa: E402, F401
from app.db import Base  # noqa: E402
from app.models import SystemSettings  # noqa: E402
from app.models.settings import DEFAULT_MAX_RETENTION_S, DEFAULT_RETENTION_S  # noqa: E402

ALEMBIC_INI = Path(__file__).resolve().parents[1] / "alembic.ini"


@pytest.fixture(scope="session")
def postgres_url() -> Iterator[str]:
    from testcontainers.community.postgres import PostgresContainer

    with PostgresContainer("postgres:16-alpine", driver="psycopg") as container:
        url = container.get_connection_url()
        config = Config(str(ALEMBIC_INI))
        config.set_main_option("sqlalchemy.url", url)
        config.attributes["configure_logger"] = False
        command.upgrade(config, "head")
        yield url


@pytest.fixture(scope="session")
def redis_url() -> Iterator[str]:
    from testcontainers.community.redis import RedisContainer

    with RedisContainer("redis:7-alpine") as container:
        host = container.get_container_host_ip()
        port = container.get_exposed_port(6379)
        yield f"redis://{host}:{port}/0"


@pytest.fixture(scope="session")
def _engine(postgres_url: str) -> Iterator[sqlalchemy.Engine]:
    engine = sqlalchemy.create_engine(postgres_url)
    yield engine
    engine.dispose()


@pytest.fixture
def db(_engine: sqlalchemy.Engine) -> Iterator[Session]:
    tables = ", ".join(table.name for table in Base.metadata.sorted_tables)
    if tables:
        with _engine.begin() as connection:
            # TRUNCATE nie uruchamia wyzwalaczy wierszowych, więc czyści też dziennik audytu.
            connection.exec_driver_sql(f"TRUNCATE {tables} RESTART IDENTITY CASCADE")
            # Wiersz ustawień wstawia migracja; po TRUNCATE trzeba go odtworzyć.
            connection.execute(
                sqlalchemy.insert(SystemSettings).values(
                    id=1,
                    default_retention_s=DEFAULT_RETENTION_S,
                    max_retention_s=DEFAULT_MAX_RETENTION_S,
                    updated_at=sqlalchemy.func.now(),
                )
            )
    session = Session(bind=_engine, expire_on_commit=False)
    yield session
    session.rollback()
    session.close()


@pytest.fixture
def redis_client(redis_url: str) -> Iterator[redis_lib.Redis]:
    client = redis_lib.Redis.from_url(redis_url)
    client.flushdb()
    yield client
    client.close()


@dataclass
class FrozenClock:
    now: datetime

    def advance(self, delta: timedelta) -> None:
        self.now += delta


@pytest.fixture
def frozen_clock(monkeypatch: pytest.MonkeyPatch) -> FrozenClock:
    clock = FrozenClock(datetime(2026, 12, 5, 12, 0, tzinfo=UTC))
    monkeypatch.setattr(app.clock, "utcnow", lambda: clock.now)
    return clock


@pytest.fixture
def store(redis_client):
    from app.sessions import SessionStore

    return SessionStore(redis_client)


@pytest.fixture
def client(db, store):
    from fastapi.testclient import TestClient

    from app.db import get_db
    from app.deps import get_session_store
    from app.main import create_app

    application = create_app()
    application.dependency_overrides[get_db] = lambda: db
    application.dependency_overrides[get_session_store] = lambda: store
    with TestClient(application, base_url="https://testserver") as test_client:
        yield test_client


class _SilentVoiceConverter:
    def convert(self, mono16k, speaker):
        import numpy as np

        return np.zeros_like(mono16k)


@pytest.fixture(autouse=True)
def silent_voice(monkeypatch):
    """Render i podgląd wyniku zmieniają głos osób postronnych (M5), a testy nie mają modeli
    kNN-VC: domyślny konwerter to atrapa zwracająca ciszę. Test może podać własny (argument
    ``voice`` renderu albo ``monkeypatch``)."""
    import app.previews
    import app.processing

    stub = lambda settings: _SilentVoiceConverter()  # noqa: E731
    monkeypatch.setattr(app.previews, "make_converter", stub)
    monkeypatch.setattr(app.processing, "make_converter", stub)
