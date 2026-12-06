# Obraz backendu (API) i workera Celery. Budowany z katalogu głównego repozytorium.
FROM python:3.12-slim

RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*

COPY --from=ghcr.io/astral-sh/uv:0.12 /uv /usr/local/bin/uv

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never

WORKDIR /srv/velum

# Najpierw same zależności, żeby zmiany w kodzie nie unieważniały tej warstwy.
COPY pyproject.toml uv.lock .python-version ./
COPY backend/pyproject.toml backend/
COPY engine/pyproject.toml engine/
RUN uv sync --frozen --no-dev --package velum-backend --no-install-workspace

COPY engine engine
COPY backend backend
RUN uv sync --frozen --no-dev --package velum-backend

# Katalog danych należy do użytkownika velum; pusty wolumen dziedziczy właściciela z obrazu.
RUN useradd --system --uid 1000 --no-create-home velum \
    && mkdir -p /data \
    && chown velum /data
USER velum

ENV PATH="/srv/velum/.venv/bin:$PATH"
WORKDIR /srv/velum/backend
EXPOSE 8000
# Migracje przy starcie; nagłówki X-Forwarded-* przyjmowane od Caddy (port 8000 nie jest
# publikowany na hoście), dzięki czemu audyt zapisuje prawdziwy adres klienta.
CMD ["sh", "-c", "alembic upgrade head && exec uvicorn app.main:app --host 0.0.0.0 --port 8000 --proxy-headers --forwarded-allow-ips='*'"]
