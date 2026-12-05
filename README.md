# Velum

System automatycznej anonimizacji materiałów wideo i audio. Wykrywa i maskuje twarze, tablice rejestracyjne i dane osobowe w kadrze, wycina dane osobowe z mowy i zmienia głos wszystkich osób poza reporterem. Redaktor przegląda i poprawia wynik przed publikacją, a oryginał trafia do zaszyfrowanego sejfu na ustalony czas.

Projekt zespołowy z Inżynierii Oprogramowania (AGH). Aplikacja działa w całości na serwerze klienta (on-premise).

## Wymagania

- Docker z Docker Compose (np. Docker Desktop),
- do pracy nad kodem: [uv](https://docs.astral.sh/uv/) (Python 3.12 instaluje się automatycznie) i Node.js 24,
- opcjonalnie: karta NVIDIA i NVIDIA Container Toolkit (bez GPU wszystko działa na CPU, wolniej).

## Uruchomienie

```bash
cp .env.example .env      # ustaw własne hasło do bazy i klucz VELUM_SECRET_KEY w .env
docker compose up -d --build
```

Klucz `VELUM_SECRET_KEY` (32 losowe bajty w base64) generuje polecenie:

```bash
python -c "import base64, secrets; print(base64.b64encode(secrets.token_bytes(32)).decode())"
```

Nie zmieniaj klucza po pierwszym uruchomieniu: zaszyfrowanych nim danych (np. sekretów 2FA) nie da się potem odczytać.

Hasło bazy (`POSTGRES_PASSWORD`) jest ustawiane tylko przy pierwszym starcie, gdy wolumen bazy jest pusty. Późniejsza zmiana w `.env` wymaga zmiany hasła w samej bazie (`ALTER USER`) albo usunięcia danych poleceniem `docker compose down -v`.

Migracje bazy uruchamiają się automatycznie przy starcie backendu. Pierwsze konto administratora:

```bash
docker compose exec backend python -m app.cli create-admin admin
```

Polecenie wypisuje hasło tymczasowe. Przy pierwszym logowaniu trzeba je zmienić i skonfigurować kod 2FA w aplikacji uwierzytelniającej (np. Google Authenticator, Aegis).

Aplikacja jest dostępna pod adresem https://localhost. Certyfikat wystawia wewnętrzne CA Caddy, więc przeglądarka pokaże ostrzeżenie, dopóki nie zaufasz temu CA. Zapytania HTTP są przekierowywane na HTTPS (tylko TLS 1.3).

Stan systemu:

```bash
docker compose ps
curl -k https://localhost/api/health/ready   # {"status":"ok","database":true,"redis":true}
```

Zatrzymanie: `docker compose down` (dane zostają w wolumenach; `docker compose down -v` usuwa także dane).

### Uruchomienie z GPU

```bash
docker compose -f docker-compose.yml -f docker-compose.gpu.yml up -d --build
```

## Praca nad kodem

```bash
uv sync                       # środowisko Pythona (backend + silnik)
uv run pytest                 # testy Pythona
uv run ruff check .           # lint
uv run ruff format .          # formatowanie

cd frontend
npm ci
npm run dev                   # serwer deweloperski
npm test                      # testy
npm run lint
```

## Struktura repozytorium

| Katalog | Zawartość |
|---|---|
| `backend/` | API w FastAPI i worker Celery (pakiet `app`) |
| `engine/` | silnik anonimizacji (pakiet `velum_engine`) |
| `frontend/` | interfejs w React + TypeScript |
| `deploy/` | Dockerfile'e i konfiguracja Caddy (reverse proxy z TLS) |
| `docs/plans/` | roadmapa i plany kamieni milowych |

## Zasady pracy

- Nie commitujemy bezpośrednio na `main`. Każda zmiana powstaje na gałęzi (`feat/…`, `fix/…`, `docs/…`) i trafia do `main` przez pull request.
- Commity są małe, po jednej logicznej zmianie, w formacie [Conventional Commits](https://www.conventionalcommits.org/): `feat(backend): …`, `fix: …`, `test: …`, `docs: …`, `build: …`, `ci: …`.
- Przed pushem: `uv run ruff check .`, `uv run ruff format --check .`, `uv run pytest` oraz `npm run lint && npm test` w `frontend/`. To samo sprawdza CI.
- Modele AI pochodzą z gotowych, wytrenowanych pakietów; nie trenujemy własnych modeli.
