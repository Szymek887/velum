# Velum

System automatycznej anonimizacji materiałów wideo i audio. Wykrywa i maskuje twarze, tablice rejestracyjne i dane osobowe w kadrze, wycina dane osobowe z mowy i zmienia głos wszystkich osób poza reporterem. Redaktor przegląda i poprawia wynik przed publikacją, a oryginał trafia do zaszyfrowanego sejfu na ustalony czas.

Projekt zespołowy z Inżynierii Oprogramowania (AGH). Aplikacja działa w całości na serwerze klienta (on-premise).

## Wymagania

- Docker z Docker Compose (np. Docker Desktop),
- do pracy nad kodem: [uv](https://docs.astral.sh/uv/) (Python 3.12 instaluje się automatycznie) i Node.js 24,
- opcjonalnie: karta NVIDIA i NVIDIA Container Toolkit (bez GPU wszystko działa na CPU, wolniej).

## Uruchomienie

```bash
cp .env.example .env      # ustaw własne hasło do bazy w .env
mkdir -p secrets
python -c "import base64, secrets; print(base64.b64encode(secrets.token_bytes(32)).decode())" > secrets/master.key
docker compose up -d --build
```

Polecenia są dla powłoki bash (na Windows: Git Bash lub WSL). W Windows PowerShell przekierowanie `>` zapisuje plik w UTF-16, przez co klucza nie da się odczytać.

### Klucz główny

Plik `secrets/master.key` zawiera klucz główny (32 losowe bajty w base64). Kontenery `backend` i `worker` dostają go jako Docker secret (`/run/secrets/velum_master_key`); nie trafia on do bazy ani na wolumen danych. Wyprowadzane są z niego klucze szyfrujące sekrety 2FA w bazie oraz klucze poszczególnych zadań w sejfie.

- **Utrata klucza oznacza utratę wszystkich oryginałów w sejfie i sekretów 2FA.** Zrób kopię zapasową pliku i przechowuj ją oddzielnie od danych.
- Nie zmieniaj klucza po pierwszym uruchomieniu: zaszyfrowanych nim danych nie da się potem odczytać.
- Na produkcji plik powinien leżeć na innym nośniku niż dane (NF-10). Uprawnienia muszą pozwalać na odczyt użytkownikowi `velum` (uid 1000) w kontenerze.
- Katalog `secrets/` jest w `.gitignore`; nigdy nie commituj klucza.

### Sejf i retencja

Oryginały i dane pośrednie zadań są zapisywane na wolumenie `velum-data` wyłącznie w postaci zaszyfrowanej (AES-256-GCM, osobny klucz dla każdego zadania). Usługa `scheduler` (Celery beat) co 30 s zleca workerowi usuwanie danych, których retencja minęła, oraz wygaszanie zadań czekających na przegląd dłużej niż 7 dni. Usunięcie polega na zniszczeniu klucza zadania (crypto-shredding), a potem plików; każde trafia do dziennika audytu. Domyślną i maksymalną retencję (od 5 s do 7 dni) ustawia administrator.

### Aktualizacja z wersji M1

Wersja M1 używała zmiennej `VELUM_SECRET_KEY`, której już nie ma; zmienił się też format zaszyfrowanych sekretów 2FA. Środowisko z M1 trzeba wyczyścić (`docker compose down -v`), wygenerować `secrets/master.key` jak wyżej i uruchomić system ponownie. Zmienną `VELUM_SECRET_KEY` można usunąć z `.env`.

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
| `secrets/` | klucz główny (tworzony lokalnie, poza repozytorium) |
| `docs/plans/` | roadmapa i plany kamieni milowych |

## Zasady pracy

- Nie commitujemy bezpośrednio na `main`. Każda zmiana powstaje na gałęzi (`feat/…`, `fix/…`, `docs/…`) i trafia do `main` przez pull request.
- Commity są małe, po jednej logicznej zmianie, w formacie [Conventional Commits](https://www.conventionalcommits.org/): `feat(backend): …`, `fix: …`, `test: …`, `docs: …`, `build: …`, `ci: …`.
- Przed pushem: `uv run ruff check .`, `uv run ruff format --check .`, `uv run pytest` oraz `npm run lint && npm test` w `frontend/`. To samo sprawdza CI.
- Modele AI pochodzą z gotowych, wytrenowanych pakietów; nie trenujemy własnych modeli.
