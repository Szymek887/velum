# Obraz backendu (API) i workera Celery. Budowany z katalogu głównego repozytorium.
FROM python:3.12-slim

RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg libgl1 libglib2.0-0 \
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
# Pamięć podręczna uv tylko w czasie budowy (BuildKit), nie w warstwie obrazu.
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --package velum-backend --no-install-workspace

# Gotowe modele (twarze, tablice, mowa) wbudowane w obraz przed kodem aplikacji, więc zmiana
# kodu nie pobiera ich ponownie. Skrypt korzysta tylko z bibliotek zainstalowanych powyżej.
# Pobierane są Whisper (nazwa z VELUM_WHISPER_MODEL), modele mówców sherpa-onnx, ECAPA oraz
# kNN-VC z cechami puli głosów docelowych (torch.hub w $VELUM_MODELS_DIR/torch); żaden nie
# wymaga konta ani tokenu. libsndfile nie jest potrzebny: kółko `soundfile` ma go w pakiecie.
ARG VELUM_WHISPER_MODEL=large-v3-turbo
ENV VELUM_MODELS_DIR=/opt/velum/models \
    VELUM_WHISPER_MODEL=$VELUM_WHISPER_MODEL
COPY engine/velum_engine/models.py /tmp/fetch_models.py
RUN .venv/bin/python /tmp/fetch_models.py fetch "$VELUM_MODELS_DIR" --whisper "$VELUM_WHISPER_MODEL" \
    && rm /tmp/fetch_models.py \
    && chmod -R a+rX /opt/velum

# Działający system nie łączy się z internetem: Hugging Face i torch.hub czytają tylko dysk.
ENV HF_HUB_OFFLINE=1 \
    TORCH_HOME=/opt/velum/models/torch

COPY engine engine
COPY backend backend
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --package velum-backend

# Użytkownik velum ma zapisywalny HOME (pamięci podręczne bibliotek). Katalog danych należy
# do niego; pusty wolumen dziedziczy właściciela z obrazu.
RUN useradd --system --uid 1000 --create-home --home-dir /home/velum velum \
    && mkdir -p /data \
    && chown velum /data
USER velum

ENV PATH="/srv/velum/.venv/bin:$PATH"
WORKDIR /srv/velum/backend
EXPOSE 8000
# Migracje przy starcie; nagłówki X-Forwarded-* przyjmowane od Caddy (port 8000 nie jest
# publikowany na hoście), dzięki czemu audyt zapisuje prawdziwy adres klienta.
CMD ["sh", "-c", "alembic upgrade head && exec uvicorn app.main:app --host 0.0.0.0 --port 8000 --proxy-headers --forwarded-allow-ips='*'"]
