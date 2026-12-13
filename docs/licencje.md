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
| Whisper (`tiny` w testach, `large-v3-turbo` domyślnie), wagi przekonwertowane do CTranslate2 | transkrypcja mowy | OpenAI, pobierane przez `faster-whisper` z Hugging Face | MIT | bez ograniczeń |
| Segmentacja mówców pyannote 3.0 (`sherpa-onnx-pyannote-segmentation-3-0`) | diaryzacja | wydanie `speaker-segmentation-models` projektu sherpa-onnx | MIT | bez ograniczeń |
| WeSpeaker ResNet34 VoxCeleb (`wespeaker_en_voxceleb_resnet34_LM.onnx`) | wektory mówców w diaryzacji | wydanie `speaker-recongition-models` projektu sherpa-onnx | kod WeSpeaker: Apache-2.0; **licencję wag z karty modelu sprawdzić przy wdrożeniu** (model wytrenowany na VoxCeleb) | do sprawdzenia warunków wag i zbioru VoxCeleb |
| ECAPA-TDNN VoxCeleb (`speechbrain/spkrec-ecapa-voxceleb`) | rozpoznanie reportera po głosie | SpeechBrain, Hugging Face | Apache-2.0 (model wytrenowany na VoxCeleb) | do sprawdzenia warunków zbioru VoxCeleb |
| WavLM-Large i HiFi-GAN (kNN-VC) | zmiana głosu | `bshall/knn-vc`, wydanie `v0.1` | kNN-VC: MIT; WavLM: MIT | bez ograniczeń |
| Silero VAD (`silero_vad_v6.onnx`, w pakiecie `faster-whisper`) | wykrywanie mowy (mowa poza turami diaryzacji, długość mowy w próbce głosu) | `snakers4/silero-vad` | MIT | bez ograniczeń |
| LibriSpeech `test-clean`, 8 mówców po ok. 5 min | głosy docelowe zmiany głosu (zapisane tylko jako cechy WavLM; nagrań nie przechowujemy) | OpenSLR | CC BY 4.0 (wymagane uznanie autorstwa: Panayotov i in.) | bez ograniczeń, z uznaniem autorstwa |
| Piper i głosy `pl_PL-gosia-medium`, `pl_PL-darkman-medium`, `en_US-lessac-medium`, `en_US-ryan-medium` | synteza nagrań do testów (tylko grupa `dev`, nie trafia do obrazu) | `rhasspy/piper-voices` | głosy: licencje z kart modeli; pakiet `piper-tts` 1.9.0: GPL-3.0-or-later (nie MIT, jak sądzono przy planowaniu) | nie dotyczy: tylko testy |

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
| `scikit-image`, `scipy` | 0.26.0, 1.18.1 | BSD-3-Clause | `scipy` jest też zależnością bezpośrednią (M5), `scikit-image` ciągnie `insightface` |
| `spacy` | 3.8.18 | MIT | |
| `faster-whisper` | 1.2.1 | MIT | używa `ctranslate2` 4.9.2 (MIT) |
| `sherpa-onnx`, `sherpa-onnx-core` | 2.0.4 | Apache-2.0 | `sherpa-onnx-core` zawiera własny `onnxruntime`, niezależny od tego z M4 |
| `speechbrain` | 1.1.2 | Apache-2.0 | ciągnie `huggingface-hub` (Apache-2.0), `sentencepiece` (Apache-2.0), `hyperpyyaml` (Apache-2.0) |
| `torch`, `torchaudio` (wersja CPU z indeksu `download.pytorch.org/whl/cpu`) | 2.15.0, 2.11.1 | BSD-3-Clause (PyTorch); w kole także składniki Apache-2.0, MIT, BSL-1.0 | wariant GPU poza zakresem |
| `piper-tts` (tylko grupa `dev`) | 1.9.0 | GPL-3.0-or-later | tylko testy; nie jest instalowany w obrazie |

### Zależności przechodnie pominięte w M4

Biblioteki ciągnięte pośrednio przez pakiety wizji, nieujęte wcześniej w liście (M4 pkt 9). Nowych licencji GPL i AGPL poza opisanymi (`av`, `pl_core_news_sm`, `piper-tts` w testach) nie ma.

| Paczka | Licencja | Skąd |
|---|---|---|
| `pillow` | MIT-CMU (HPND) | `insightface`, `rapidocr`, `matplotlib` |
| `onnx` | Apache-2.0 | `insightface` |
| `shapely`, `pyclipper` | BSD-3-Clause, MIT | `rapidocr` |
| `matplotlib` | licencja matplotlib (oparta na licencji PSF) | `insightface`, `supervision` |
| `omegaconf` | BSD-3-Clause | `rapidocr` |
| `protobuf` | BSD-3-Clause | `onnx` |
| `requests` | Apache-2.0 | wiele pakietów |

### Zależności przechodnie M5

Biblioteki ciągnięte pośrednio przez pakiety mowy. Nowych licencji GPL i AGPL nie ma.

| Paczka | Licencja | Skąd |
|---|---|---|
| `soundfile` | BSD-3-Clause (koło zawiera `libsndfile`, LGPL-2.1) | `speechbrain` |
| `joblib`, `cloudpickle` | BSD-3-Clause | `speechbrain` |
| `tokenizers` | Apache-2.0 | `faster-whisper` |
| `sympy`, `mpmath` | BSD-3-Clause | `torch` |
| `fsspec`, `filelock` | BSD-3-Clause, MIT | `torch`, `huggingface-hub` |
| `ruamel.yaml` | MIT | `hyperpyyaml` |
| `hf-xet`, `httpx2`, `httpcore2`, `truststore` | Apache-2.0, BSD-3-Clause, BSD-3-Clause, MIT | `huggingface-hub` |
| `pathvalidate` | MIT | `piper-tts` (tylko grupa `dev`, nie trafia do obrazu) |

## Biblioteki backendu (`backend`)

| Paczka | Licencja | Uwagi |
|---|---|---|
| `fastapi`, `pydantic`, `pydantic-settings`, `sqlalchemy`, `alembic`, `redis`, `argon2-cffi`, `pyotp` | MIT | |
| `uvicorn`, `celery`, `httpx` | BSD-3-Clause | |
| `av` (PyAV) | BSD-3-Clause | dekodowanie próbki głosu (M5); wersja i uwagi o GPL jak w silniku |
| `cryptography` | Apache-2.0 lub BSD-3-Clause | |
| `psycopg` | LGPL-3.0 | używany jako biblioteka, bez zmian |
| `tzdata` | Apache-2.0 | |

## Biblioteki frontendu (`frontend`)

Paczki trafiające do aplikacji w przeglądarce (`dependencies` w `frontend/package.json`):

| Paczka | Licencja | Uwagi |
|---|---|---|
| `react`, `react-dom`, `react-router` | MIT | |
| `@tanstack/react-query` | MIT | |
| `@radix-ui/react-dialog`, `@radix-ui/react-alert-dialog`, `@radix-ui/react-tabs` | MIT | okna dialogowe i karty dostępne z klawiatury |
| `lucide-react` | ISC | ikony |
| `qrcode` | MIT | kod QR konfiguracji 2FA generowany lokalnie w przeglądarce, bez usług zewnętrznych |

Zależności przechodnie tych paczek (54, stan z M6) mają licencje MIT (46) albo ISC (8, m.in. `yargs-parser` i `cliui` z części wiersza poleceń `qrcode`, która nie trafia do zbudowanej aplikacji). Narzędzia deweloperskie (Vite, Vitest, Testing Library, axe-core, Playwright, oxlint, TypeScript) nie są dystrybuowane z aplikacją.

Sprawdzenie: `cd frontend && npm ls --omit=dev --all`, a licencja każdej paczki jest w polu `license` jej `package.json`.

## Usługi w kontenerach

| Obraz | Licencja |
|---|---|
| PostgreSQL 16 | PostgreSQL License |
| Redis 7 | BSD-3-Clause (wersje 7.x do 7.2) / RSALv2 i SSPLv1 (od 7.4) |
| Caddy | Apache-2.0 |
