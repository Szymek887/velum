# M0: fundament repozytorium — plan implementacji

> **Dla agentów:** wymagany sub-skill: superpowers:subagent-driven-development (zalecany) lub superpowers:executing-plans. Kroki używają checkboxów (`- [ ]`) do śledzenia postępu.

**Cel:** pusty, ale działający szkielet Velum: `docker compose up` stawia bazę, Redis, backend, worker i frontend za proxy HTTPS, a CI na GitHubie uruchamia lint i testy.

**Architektura:** workspace `uv` z dwoma pakietami Pythona (`backend` – aplikacja FastAPI i worker Celery, `engine` – pakiet `velum_engine`, na razie pusty), frontend w Vite + React + TS, serwowany jako statyczne pliki przez Caddy, który jest też reverse proxy z TLS 1.3 dla `/api`. Worker używa tego samego obrazu co backend.

**Tech stack:** Python 3.12, uv, ruff, pytest, FastAPI, pydantic-settings, SQLAlchemy + psycopg 3, redis-py, Celery, Node 24, Vite, React, TypeScript, Vitest, Testing Library, Docker Compose, Caddy 2, PostgreSQL 16, Redis 7, GitHub Actions.

**Specyfikacja:** dokumentacja wymagań zespołu (poza repo), rozdz. 6.2 (NF-12, NF-20, NF-21), rozdz. 10 (architektura), rozdz. 14 (technologie). Roadmapa: `docs/plans/2026-12-04-roadmapa.md`.

## Ograniczenia globalne

- Python `3.12` (`.python-version`), zależności Pythona tylko przez `uv` z `uv.lock` w repo.
- Uruchomienie całości: `docker compose up` (NF-20); domyślnie bez GPU, GPU przez `docker-compose.gpu.yml`.
- Wyłącznie HTTPS, TLS 1.3 (NF-12); HTTP przekierowuje na HTTPS.
- Maksymalnie 3 zadania przetwarzane równolegle (rozdz. 1.4) → worker Celery z `--concurrency=3`.
- Interfejs po polsku (NF-17): `<html lang="pl">`, wszystkie teksty po polsku.
- Repozytorium z instrukcją uruchomienia (NF-21) → `README.md`.
- Pliki tekstowe z końcami linii LF (zespół pracuje na Windows, kontenery na Linuksie).
- Kod Pythona przechodzi `ruff check` i `ruff format --check` przed każdym commitem.
- Commity małe, w formacie Conventional Commits; praca na gałęzi `feat/m0-fundament`.

## Przegląd ryzyk

1. **Backend startuje przed bazą** → `depends_on: condition: service_healthy`, a `/api/health/ready` zwraca 503 (nie wyjątek), gdy baza lub Redis nie odpowiadają. Test w zadaniu 3.
2. **Sprawdzenie gotowości wisi, gdy Redis/Postgres nie odpowiada** → timeout 2 s w obu sprawdzeniach. Test w zadaniu 3.
3. **Brak `.env`** → compose kończy się czytelnym komunikatem dzięki `${POSTGRES_PASSWORD:?…}`. Weryfikacja w zadaniu 6.
4. **Odświeżenie podstrony SPA (np. `/zadania/1`)** → Caddy zwraca `index.html` (`try_files`). Weryfikacja w zadaniu 6.
5. **CRLF z Windows w skryptach i plikach konfiguracyjnych w kontenerach** → `.gitattributes` z `eol=lf`. Weryfikacja w zadaniu 1.

---

### Zadanie 1: higiena repozytorium

**Pliki:**
- Utwórz: `.gitattributes`, `.gitignore`, `.editorconfig`

- [ ] **Krok 1:** `.gitattributes`: `* text=auto eol=lf` oraz `*.png *.jpg *.mp4 *.mov *.mp3 binary`.
- [ ] **Krok 2:** `.gitignore`: Python (`__pycache__/`, `.venv/`, `.pytest_cache/`, `.ruff_cache/`), Node (`node_modules/`, `dist/`), `.env`, dane lokalne (`data/`), IDE (`.idea/`, `.vscode/`), `*.docx` (dokumentacja zostaje poza repo).
- [ ] **Krok 3:** `.editorconfig`: UTF-8, LF, wcięcie 4 spacje dla `*.py`, 2 spacje dla `*.{ts,tsx,js,json,yml,yaml,css,html}`.
- [ ] **Krok 4:** `git add --renormalize .` i weryfikacja: `git ls-files --eol` pokazuje `i/lf` dla wszystkich plików.
- [ ] **Krok 5:** trzy osobne commity: `chore: dodaj .gitattributes z końcami linii LF`, `chore: dodaj .gitignore`, `chore: dodaj .editorconfig`.

### Zadanie 2: workspace Pythona i pakiet silnika

**Pliki:**
- Utwórz: `pyproject.toml` (root), `.python-version`, `engine/pyproject.toml`, `engine/velum_engine/__init__.py`, `engine/tests/test_package.py`

**Interfejsy:**
- Produkuje: pakiet `velum-engine` (import `velum_engine`), `velum_engine.__version__: str`.

- [ ] **Krok 1:** root `pyproject.toml`: `[tool.uv.workspace] members = ["backend", "engine"]`, grupa dev (`pytest`, `ruff`), `[tool.ruff]` (`target-version = "py312"`, `line-length = 100`, reguły `E, F, I, UP, B`), `[tool.pytest.ini_options] testpaths = ["backend/tests", "engine/tests"]`. `.python-version` = `3.12`.
- [ ] **Krok 2:** test:

```python
def test_package_exposes_version():
    import velum_engine
    assert velum_engine.__version__ == "0.1.0"
```

- [ ] **Krok 3:** `uv run pytest engine` → FAIL (brak pakietu).
- [ ] **Krok 4:** `engine/pyproject.toml` (nazwa `velum-engine`, `requires-python = ">=3.12,<3.13"`, build backend `hatchling`), `__init__.py` z `__version__ = "0.1.0"`.
- [ ] **Krok 5:** `uv sync` i `uv run pytest engine` → PASS; `uv run ruff check .` → brak błędów.
- [ ] **Krok 6:** commity: `build: dodaj workspace uv i konfigurację ruff/pytest`, `feat(engine): dodaj szkielet pakietu velum_engine` (z `uv.lock`).

### Zadanie 3: backend FastAPI z kontrolą zdrowia

**Pliki:**
- Utwórz: `backend/pyproject.toml`, `backend/app/__init__.py`, `backend/app/config.py`, `backend/app/health.py`, `backend/app/main.py`, `backend/tests/test_health.py`

**Interfejsy:**
- Konsumuje: `velum-engine` jako zależność workspace (`[tool.uv.sources] velum-engine = { workspace = true }`).
- Produkuje:
  - `app.config.Settings` (pydantic-settings, prefiks env `VELUM_`): `database_url: str`, `redis_url: str`; `get_settings() -> Settings` (cache).
  - `app.health.check_database(url: str, timeout_s: float = 2.0) -> bool`, `app.health.check_redis(url: str, timeout_s: float = 2.0) -> bool` — nigdy nie rzucają wyjątku.
  - `app.main.create_app() -> FastAPI`, `app.main.app`.
  - `GET /api/health` → 200 `{"status": "ok"}` (liveness); `GET /api/health/ready` → 200 `{"status": "ok", "database": true, "redis": true}` albo 503 z `"status": "error"` i flagami.

- [ ] **Krok 1:** testy (`fastapi.testclient.TestClient`, sprawdzenia podmieniane przez `monkeypatch` na `app.main`):
  - `test_liveness_returns_ok` → 200, `{"status": "ok"}`.
  - `test_ready_returns_ok_when_dependencies_up` → 200, `database` i `redis` = `True`.
  - `test_ready_returns_503_when_database_down` → 503, `"status": "error"`, `"database": False`.
  - `test_check_database_returns_false_for_unreachable_host` → `check_database("postgresql+psycopg://u:p@127.0.0.1:1/x", timeout_s=0.5) is False` i trwa < 3 s.
  - `test_check_redis_returns_false_for_unreachable_host` → analogicznie dla `redis://127.0.0.1:1/0`.
- [ ] **Krok 2:** `uv run pytest backend` → FAIL.
- [ ] **Krok 3:** implementacja: `check_database` przez `sqlalchemy.create_engine(url, connect_args={"connect_timeout": ...})` i `SELECT 1`; `check_redis` przez `redis.Redis.from_url(url, socket_connect_timeout=..., socket_timeout=...).ping()`; oba łapią `Exception` i zwracają `False` (logują ostrzeżenie).
- [ ] **Krok 4:** `uv run pytest backend` → PASS, `uv run ruff check .` czysto.
- [ ] **Krok 5:** commity: `feat(backend): dodaj konfigurację aplikacji`, `feat(backend): dodaj sprawdzanie bazy i Redis`, `feat(backend): dodaj endpointy /api/health`.

### Zadanie 4: worker Celery

**Pliki:**
- Utwórz: `backend/app/worker.py`, `backend/tests/test_worker.py`

**Interfejsy:**
- Produkuje: `app.worker.celery_app: Celery` (broker i backend wyników = `Settings.redis_url`), zadanie `app.worker.ping() -> str` o nazwie `velum.ping`.

- [ ] **Krok 1:** test: `test_ping_task_returns_pong` → `ping.apply().get() == "pong"` (wykonanie lokalne, bez brokera).
- [ ] **Krok 2:** `uv run pytest backend/tests/test_worker.py` → FAIL.
- [ ] **Krok 3:** implementacja; `task_acks_late=True` i `worker_prefetch_multiplier=1` (przygotowanie pod NF-19: przerwane zadanie wraca do kolejki).
- [ ] **Krok 4:** test → PASS.
- [ ] **Krok 5:** commit: `feat(backend): dodaj worker Celery z zadaniem ping`.

### Zadanie 5: szkielet frontendu

**Pliki:**
- Utwórz: `frontend/` (szablon `npm create vite@latest frontend -- --template react-ts`), `frontend/src/App.tsx`, `frontend/src/App.test.tsx`, `frontend/vitest.config.ts` (lub sekcja `test` w `vite.config.ts`), `frontend/src/test/setup.ts`

**Interfejsy:**
- Produkuje: `npm run build` → `frontend/dist/`; skrypty `lint`, `test` (`vitest run`), `build`.

- [ ] **Krok 1:** wygeneruj szablon, usuń przykładowe zasoby (logo, licznik, `App.css`), commit `feat(frontend): dodaj szkielet Vite + React + TypeScript`.
- [ ] **Krok 2:** dodaj Vitest, jsdom, `@testing-library/react`, `@testing-library/jest-dom`; test `renders application heading`: `screen.getByRole("heading", { level: 1, name: "Velum" })` istnieje.
- [ ] **Krok 3:** `npm test` → FAIL (szablon nie ma takiego nagłówka).
- [ ] **Krok 4:** `App.tsx`: `<main>` z `<h1>Velum</h1>` i akapitem „System anonimizacji materiałów wideo i audio”; `index.html`: `lang="pl"`, `<title>Velum</title>`.
- [ ] **Krok 5:** `npm test`, `npm run lint`, `npm run build` → wszystko przechodzi.
- [ ] **Krok 6:** commity: `test(frontend): dodaj konfigurację Vitest`, `feat(frontend): dodaj stronę startową po polsku`.

### Zadanie 6: obrazy Dockera, Caddy i docker-compose

**Pliki:**
- Utwórz: `deploy/backend.Dockerfile`, `deploy/web.Dockerfile`, `deploy/Caddyfile`, `docker-compose.yml`, `.env.example`

**Interfejsy:**
- Konsumuje: `app.main:app`, `app.worker.celery_app`, `/api/health/ready`, `frontend/dist`.
- Produkuje: usługi `db`, `redis`, `backend`, `worker`, `web`; zmienne `.env`: `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB`, `VELUM_DOMAIN` (domyślnie `localhost`).

- [ ] **Krok 1:** `deploy/backend.Dockerfile`: `python:3.12-slim`, `apt-get install ffmpeg`, `uv sync --frozen --no-dev --package velum-backend`, użytkownik nie-root, domyślne polecenie `uvicorn app.main:app --host 0.0.0.0 --port 8000`.
- [ ] **Krok 2:** `deploy/web.Dockerfile`: etap `node:24-alpine` (`npm ci && npm run build`), etap `caddy:2-alpine` z `dist/` w `/srv` i `Caddyfile`.
- [ ] **Krok 3:** `deploy/Caddyfile`:

```
{$VELUM_DOMAIN:localhost} {
	tls {
		issuer internal
		protocols tls1.3
	}
	handle /api/* {
		reverse_proxy backend:8000
	}
	handle {
		root * /srv
		try_files {path} /index.html
		file_server
	}
}
```

- [ ] **Krok 4:** `docker-compose.yml`: `db` (`postgres:16-alpine`, wolumen, healthcheck `pg_isready`), `redis` (`redis:7-alpine`, healthcheck `redis-cli ping`), `backend` (healthcheck na `/api/health/ready`, `depends_on` z `service_healthy`), `worker` (ten sam obraz, `celery -A app.worker worker --concurrency=3 --loglevel=info`), `web` (porty `80:80`, `443:443`, `depends_on: backend`). Hasło jako `${POSTGRES_PASSWORD:?Ustaw POSTGRES_PASSWORD w pliku .env}`; `VELUM_DATABASE_URL` i `VELUM_REDIS_URL` składane w compose.
- [ ] **Krok 5:** `.env.example` z wartościami przykładowymi i komentarzami po polsku.
- [ ] **Krok 6:** weryfikacja:
  - bez `.env`: `docker compose config` kończy się komunikatem „Ustaw POSTGRES_PASSWORD w pliku .env”;
  - `cp .env.example .env && docker compose up -d --build`, wszystkie usługi `healthy`/`running` w `docker compose ps`;
  - `curl -k https://localhost/api/health/ready` → `{"status":"ok","database":true,"redis":true}`;
  - `curl -k https://localhost/zadania/1` → 200 z HTML strony;
  - `curl -I http://localhost` → przekierowanie 308 na `https://`;
  - `docker compose exec worker celery -A app.worker inspect ping` → `pong`.
- [ ] **Krok 7:** commity: `build: dodaj obraz backendu i workera`, `build: dodaj obraz web z Caddy i TLS 1.3`, `build: dodaj docker-compose dla całego systemu`, `chore: dodaj .env.example`.

### Zadanie 7: opcjonalne GPU

**Pliki:**
- Utwórz: `docker-compose.gpu.yml`

- [ ] **Krok 1:** nadpisanie usługi `worker`: `deploy.resources.reservations.devices: [{driver: nvidia, count: all, capabilities: [gpu]}]` i `VELUM_DEVICE=cuda`.
- [ ] **Krok 2:** weryfikacja (bez GPU da się sprawdzić tylko poprawność): `docker compose -f docker-compose.yml -f docker-compose.gpu.yml config -q` → kod 0.
- [ ] **Krok 3:** commit: `build: dodaj opcjonalną konfigurację GPU`.

### Zadanie 8: CI w GitHub Actions

**Pliki:**
- Utwórz: `.github/workflows/ci.yml`

- [ ] **Krok 1:** wyzwalacze `push` na `main` i `pull_request`; trzy zadania:
  - `python`: `astral-sh/setup-uv`, `uv sync --frozen`, `uv run ruff check .`, `uv run ruff format --check .`, `uv run pytest`;
  - `frontend`: `actions/setup-node` (Node 24, cache npm), `npm ci`, `npm run lint`, `npm test`, `npm run build` w `frontend/`;
  - `docker`: `cp .env.example .env`, `docker compose config -q`, `docker compose build`.
- [ ] **Krok 2:** weryfikacja lokalna poleceń z kroku 1; po wypchnięciu gałęzi CI na GitHubie zielone.
- [ ] **Krok 3:** commit: `ci: dodaj workflow z lintem, testami i budowaniem obrazów`.

### Zadanie 9: instrukcja uruchomienia

**Pliki:**
- Zmień: `README.md`

- [ ] **Krok 1:** sekcje po polsku: opis projektu, wymagania (Docker z Compose; do rozwoju uv i Node 24), uruchomienie (`cp .env.example .env`, `docker compose up --build`, adres `https://localhost` i informacja o certyfikacie wewnętrznym Caddy), uruchomienie z GPU, praca deweloperska (`uv sync`, `uv run pytest`, `npm test`), struktura repo, zasady pracy (gałęzie + PR, Conventional Commits, małe commity).
- [ ] **Krok 2:** weryfikacja: wykonanie instrukcji krok po kroku na czystym klonie działa.
- [ ] **Krok 3:** commit: `docs: dodaj instrukcję uruchomienia`.
