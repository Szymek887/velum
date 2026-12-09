# Licencje bibliotek i modeli (NF-23)

Projekt jest realizowany na studiach i nie będzie używany komercyjnie. Lista pokazuje, na jakich warunkach używamy każdej biblioteki i każdego wytrenowanego modelu. Kolumna „Wdrożenie komercyjne” mówi, co trzeba by zrobić przed użyciem komercyjnym.

Wersje pochodzą z `uv.lock`, a licencje bibliotek z metadanych pakietów. Licencja kodu biblioteki nie obejmuje automatycznie wag modelu, które biblioteka pobiera, dlatego modele są wypisane osobno.

## Wytrenowane modele

| Model | Do czego | Źródło | Licencja | Wdrożenie komercyjne |
|---|---|---|---|---|
| `buffalo_l`: SCRFD-10G (`det_10g.onnx`) i ArcFace R50 (`w600k_r50.onnx`) | detekcja twarzy, rozpoznanie reportera | InsightFace, wydanie `v0.7` | tylko do niekomercyjnych badań | **wymiana modeli** albo licencja komercyjna od InsightFace |
| `yolo-v9-s-608-license-plate-end2end` | tablice rejestracyjne | `open-image-models` | kod MIT; architektura YOLOv9 (GPL-3.0) | do sprawdzenia warunków wag u autora |
| PP-OCRv6 (detekcja i rozpoznawanie tekstu), klasyfikator kierunku PP-OCR | tekst w kadrze | PaddleOCR, w pakiecie `rapidocr` | Apache-2.0 | bez ograniczeń |
| `pl_core_news_sm` 3.8.0 | imiona i nazwiska w tekście polskim | spaCy | GPL-3.0 | ok przy dostarczeniu kodu systemu na GPL albo wymiana modelu |
| `en_core_web_sm` 3.8.0 | imiona i nazwiska w tekście angielskim | spaCy | MIT | bez ograniczeń |
| VitTrack (`object_tracking_vittrack_2023sep.onnx`) | śledzenie ręcznej maski redaktora | OpenCV Zoo | Apache-2.0 | bez ograniczeń |

## Biblioteki silnika (`engine`)

| Paczka | Wersja | Licencja | Uwagi |
|---|---|---|---|
| `av` (PyAV) | 19.0.2 | BSD-3-Clause | wheel zawiera FFmpeg z `libx264` i `libx265` (GPL), więc całość podlega GPL |
| `numpy` | 2.5.5 | BSD-3-Clause | |
| `onnxruntime` | 1.32.0 | MIT | |
| `insightface` | 2.1 | MIT (kod) | wagi modeli: patrz wyżej |
| `open-image-models` | 0.6.0 | MIT | |
| `rapidocr` | 3.10.0 | Apache-2.0 | |
| `trackers` (ByteTrack) | 2.7.1 | Apache-2.0 | ciągnie `supervision` (MIT) |
| `opencv-python-headless`, `opencv-python` | 5.1.0.95 | Apache-2.0 | |
| `scikit-image`, `scipy` | 0.26.0, 1.18.1 | BSD-3-Clause | zależności `insightface` |
| `spacy` | 3.8.18 | MIT | |

## Biblioteki backendu (`backend`)

| Paczka | Licencja | Uwagi |
|---|---|---|
| `fastapi`, `pydantic`, `pydantic-settings`, `sqlalchemy`, `alembic`, `redis`, `argon2-cffi`, `pyotp` | MIT | |
| `uvicorn`, `celery`, `httpx` | BSD-3-Clause | |
| `cryptography` | Apache-2.0 lub BSD-3-Clause | |
| `psycopg` | LGPL-3.0 | używany jako biblioteka, bez zmian |
| `tzdata` | Apache-2.0 | |

## Biblioteki interfejsu (`frontend`)

| Paczka | Licencja | Uwagi |
|---|---|---|
| `react`, `react-dom`, `react-router`, `@tanstack/react-query`, `@radix-ui/react-*`, `qrcode` | MIT | w paczce wynikowej |
| `@fontsource/atkinson-hyperlegible-next`, `@fontsource/atkinson-hyperlegible-mono` | OFL-1.1 | kroje Braille Institute, w paczce wynikowej |
| `vite`, `vitest`, `oxlint`, `typescript`, `jsdom`, `msw`, `vitest-axe`, `@testing-library/*`, `otplib` | MIT | tylko do budowania i testów |
| `@playwright/test` | Apache-2.0 | tylko testy |
| `@axe-core/playwright` (z `axe-core`) | MPL-2.0 | tylko testy, bez zmian w kodzie |

## Usługi w kontenerach

| Obraz | Licencja |
|---|---|
| PostgreSQL 16 | PostgreSQL License |
| Redis 7 | BSD-3-Clause (wersje 7.x do 7.2) / RSALv2 i SSPLv1 (od 7.4) |
| Caddy | Apache-2.0 |
