# M3: przyjęcie materiału i kontrakt silnika — plan implementacji

> **Dla agentów:** wymagany sub-skill: superpowers:subagent-driven-development (zalecany) lub superpowers:executing-plans. Kroki używają checkboxów (`- [ ]`) do śledzenia postępu.

**Cel:** użytkownik wgrywa porcjami (z możliwością wznowienia) plik MP4, MOV lub MP3 albo partię do 10 plików. System sprawdza każdy plik i odrzuca niezgodne z WF-05 z komunikatem o przyczynie. Z poprawnych plików tworzy zadania ze wspólną konfiguracją. Worker przeprowadza analizę z postępem i przewidywanym czasem, na razie z pustymi detektorami. Po zatwierdzeniu przez redaktora renderuje wynik w tym samym kontenerze, kodekach, rozdzielczości i liczbie klatek co wejście. Zadanie przerwane awarią workera wraca do kolejki samo.

**Architektura:**
- **Kontrakt silnika** (`velum_engine`, bez zależności od backendu):
  - struktury `MediaInfo`, `JobConfig`, `Track`, `SpeechSegment`, `AnalysisResult`, odpowiadające encjom z rozdz. 7.1;
  - protokoły `VideoAnalyzer` i `AudioAnalyzer`, które M4 i M5 zaimplementują niezależnie;
  - funkcje `probe`, `validate`, `analyze` i `render` działające na dowolnym obiekcie plikowym z `seek`.
- **Media przez PyAV** (wiązania do bibliotek FFmpeg, wheel zawiera libx264, libx265, AAC i libmp3lame). Silnik czyta oryginał wprost z sejfu przez czytnik odszyfrowujący porcje na żądanie, więc jawna treść nie trafia na dysk (rozdz. 7.2). Dekodowanie i kodowanie zachowują znaczniki czasu klatek, a dźwięk jest kopiowany bez ponownego kodowania.
- **Upload porcjami.** Każda porcja 1 MiB jest szyfrowana kluczem uploadu w chwili odbioru, w tym samym formacie co pliki sejfu (M2). Gotowy upload staje się zadaniem: `job.id = upload.id`, ten sam klucz, a plik jest przenoszony do sejfu.
- **Kolejki Celery.** `processing` (analiza i render, najwyżej 3 naraz) oraz `maintenance` (retencja i watchdog). Każda ma osobny worker, więc długie zadania nie opóźniają usuwania danych.
- **Odporność na awarie (NF-19).** Zadanie ma licznik prób `attempt` i znacznik `heartbeat_at`. Watchdog ponawia zadanie, którego heartbeat zamarł, a przeterminowana próba sama się wycofuje.

**Tech stack:** PyAV (`av>=19`), numpy, FastAPI, SQLAlchemy + Alembic, Celery (kolejki i routing), pytest z testcontainers.

**Specyfikacja:** dokumentacja wymagań zespołu (poza repo).
- **Wymagania:** WF-05, WF-06, WF-07, WF-08, WF-09, WF-10 (retencja zadania), WF-11, WF-17, WF-23, WF-26, WF-27, NF-12, NF-19.
- **Rozdziały:** 7.1 (encje `Job`, `Track`, `SpeechSegment`, `ResultFile`), 7.2 (warunki sterujące), 7.3 (format wyniku), 10 (komponenty 2 i 3), 14 (FFmpeg).
- **Testy akceptacyjne:** T-02, T-03, T-04, T-13, T-22.
- **Wcześniejsze dokumenty:** roadmapa `docs/plans/2026-12-04-roadmapa.md` i uwaga z przeglądu M2 (osobna kolejka dla zadań porządkowych).

## Decyzje zakresu i odstępstwa od specyfikacji

- **Encja `Upload`** (spoza rozdz. 7.1) przechowuje wgrywany plik przed walidacją. Zadanie (`Job`) powstaje dopiero z poprawnego, sprawdzonego pliku, dzięki czemu stany zadania pozostają zgodne z rozdz. 7.2.
  - Upload ma własny klucz, opakowany z `upload.id` jako AAD. Zadanie dostaje `id = upload.id`, więc ten sam opakowany klucz przechodzi do `VaultEntry` bez przeszyfrowania.
  - Niedokończony albo niewykorzystany upload jest usuwany (crypto-shredding) po 24 h od ostatniej aktywności.
- **Walidacja nie ufa klientowi.** Kontener, kodeki, rozdzielczość i długość pochodzą z `probe`, nie z żądania. Pola z przykładowego JSON-a w rozdz. 7.1 (`container`, `width` itd.) są więc w API wyłącznie do odczytu.
- **Konfiguracja zadania ma dwa pola spoza rozdz. 7.1:** `mask_style` (`wypelnienie` albo `pikselizacja`, WF-17) i `audio_redaction` (`bip` albo `cisza`, WF-20).
- **Profile reporterów powstają w M4/M6.** W M3 `reporter_ids` musi być puste, bo każdy identyfikator jest nieznany. Walidacja z WF-09 (dla MP3 tylko profil z próbką głosu) dochodzi razem z profilami.
- **Reguły WF-05 doprecyzowane:**
  - **Rozdzielczość:** krótszy bok od 720 do 2160 px, dłuższy od 1280 do 3840 px, więc nagrania pionowe z telefonu są dozwolone.
  - **Długość:** odrzucamy, gdy zaokrąglona do pełnych sekund przekracza 1800 s.
  - **MP4/MOV:** dokładnie jedna ścieżka obrazu (H.264 albo H.265) i najwyżej jedna ścieżka dźwięku (AAC). Druga ścieżka dźwięku jest odrzucana, bo zostałaby bez zmiany głosu.
  - **MP3:** dokładnie jedna ścieżka dźwięku MP3. Okładka (`attached_pic`) jest ignorowana przy walidacji i usuwana z wyniku.
  - **Wynik:**
    - nie zawiera metadanych globalnych (np. lokalizacji GPS z telefonu), napisów ani strumieni danych;
    - zachowuje orientację obrazu (`rotation`);
    - przetwarzanie obrazu odbywa się w 4:2:0, 8- albo 10-bitowym, zależnie od wejścia.
- **Maska powiększona o 15%:** szerokość i wysokość ramki rosną o 15% wokół środka, potem ramka jest przycinana do kadru i wyrównywana na zewnątrz do parzystych współrzędnych. Pikselizacja używa bloków o boku `ceil(h / 5)`, gdzie `h` to wysokość wykrytego obiektu przed powiększeniem.
- **Dane pośrednie w bazie są szyfrowane kluczem zadania (WF-34):**
  - `Track.frames` (mapa masek) i `SpeechSegment.words` (transkrypcja) są zapisywane jako szyfrogram;
  - pola skalarne (kategoria, flagi, czasy) są jawne;
  - po zniszczeniu klucza wiersze są nieczytelne jeszcze przed ich usunięciem przez `PURGE_HOOKS` (T-18).
- **Zatwierdzenie i odrzucenie przez API powstają w M3,** bo render wymaga zatwierdzenia (WF-23, WF-26). Widok przeglądu jest w M6.
- **Powiadomienie o zakończeniu (WF-11)** to w M3 zmiana statusu i postęp dostępne w API. Interfejs (M6) pokaże je na podstawie odpytywania.
- **Wynik nie jest szyfrowany** (rozdz. 7.1: plik bez danych osobowych, nie podlega retencji). Leży w `data_dir/results/<job_id>/`.
- **Puste detektory.** W M3 wynik zawiera tylko maski dodane w testach, a zatwierdzenie materiału bez masek jest decyzją redaktora. Detektory dochodzą w M4 i M5.

## Ograniczenia globalne

- **Formaty wejścia (WF-05):** MP4 lub MOV z obrazem H.264 lub H.265 i dźwiękiem AAC, albo MP3. Długość ≤ 30 min (1800 s), rozdzielczość od 1280×720 do 3840×2160.
- **Partia (WF-06):** od 1 do 10 plików ze wspólną konfiguracją. Każdy plik jest osobnym zadaniem, a odrzucenie jednego nie wstrzymuje pozostałych.
- **Kategorie (WF-08):** `twarze`, `tekst`, `glos`, domyślnie wszystkie. Dla MP3 dostępna jest tylko `glos`. Kategoria wyłączona nie jest analizowana (rozdz. 7.2).
- **Język (WF-09):** `pl`, `en`, `auto`.
- **Retencja (WF-10):** od 5 s do maksimum administratora (`retention.validate_job_retention` z M2), domyślnie wartość administratora.
- **Równoległość (rozdz. 7.2):** najwyżej 3 pliki przetwarzane naraz.
- **Wynik (rozdz. 7.3, WF-26):** ten sam kontener, kodeki obrazu i dźwięku, rozdzielczość i liczba klatek co wejście. Nazwa `<nazwa_oryginalu>_anon_<RRRRMMDD>.<rozszerzenie>`, data w strefie `Europe/Warsaw`.
- **Stany (rozdz. 7.2):** `w_kolejce → analiza → do_przegladu → zatwierdzone → eksport → gotowe`, a z `do_przegladu` także `odrzucone` i `wygasle`. Błąd przetwarzania daje `blad`. Zatwierdza i odrzuca wyłącznie `redaktor`; operator dostaje 403 (T-02).
- **Niezaszyfrowane dane istnieją tylko w pamięci procesu** (rozdz. 7.2). Żaden etap (upload, `probe`, analiza, render) nie zapisuje jawnej treści oryginału na dysk.
- **Każda operacja na danych trafia do dziennika audytu** (WF-43), bez danych osobowych. Nazwa pliku nie trafia do `details`, bo może zawierać nazwisko.
- **Komunikaty po polsku.** Ruff (`check` i `format --check`) bez błędów. Małe commity w formacie Conventional Commits na gałęzi `feat/m3-upload`. W łańcuchach poleceń zawsze `set -o pipefail`.

## Przegląd ryzyk

1. **Metadane i strumienie poboczne zdradzają tożsamość lub miejsce** (lokalizacja GPS z iPhone'a, tytuł „Wywiad z Janem Kowalskim”, okładka MP3 ze zdjęciem, napisy). Wynik ma tylko ścieżki obrazu i dźwięku, bez metadanych globalnych. Testy w Task 4.
2. **Nagranie z telefonu (pionowe, z obrotem, zmienna liczba klatek na sekundę, HEVC 10-bit).** Oczekiwane: przyjęte, a wynik ma tę samą orientację, liczbę klatek i znaczniki czasu, bez rozjazdu obrazu i dźwięku. Testy w Task 2 i 4.
3. **Przerwane połączenie w środku porcji albo dwie karty wysyłające ten sam plik.** Serwer przyjmuje tylko porcję z bieżącym przesunięciem (blokada wiersza), odcina niepełny koniec pliku i podaje klientowi, od którego miejsca wznowić. Testy w Task 8.
4. **Worker zabity w trakcie analizy (NF-19), a potem stara wiadomość dostarczona ponownie.** Watchdog zwiększa `attempt` i ponawia zadanie, a stara próba przy pierwszym heartbeacie wykrywa nieaktualny `attempt` i kończy się bez zapisu. Testy w Task 10.
5. **Plik o rozszerzeniu `.mp4`, który jest czymś innym** (AVI, obraz, uszkodzony plik, `moov` na końcu po obcięciu). `probe` czyta faktyczną zawartość i zwraca komunikat „uszkodzony albo nieobsługiwany”, a nie błąd 500. Testy w Task 2 i 8.

---

### Task 1: kontrakt silnika

**Pliki:**
- Zmień: `engine/pyproject.toml` (zależności `av>=19`, `numpy>=2`)
- Utwórz: `engine/velum_engine/contract.py`, `engine/velum_engine/analyzers.py`, `engine/tests/test_contract.py`

**Interfejsy:**
- Produkuje `velum_engine.contract` (wszystkie `StrEnum` z wartościami jak w rozdz. 7.1):
  - `Category` (`twarze`, `tekst`, `glos`), `TrackCategory` (`twarz`, `tablica`, `tekst`, `recznie`), `TrackSource` (`auto`, `redaktor`), `Language` (`pl`, `en`, `auto`), `Container` (`mp4`, `mov`, `mp3`), `VideoCodec` (`h264`, `h265`, `brak`), `AudioCodec` (`aac`, `mp3`), `MaskStyle` (`wypelnienie`, `pikselizacja`), `AudioRedaction` (`bip`, `cisza`);
  - `@dataclass(frozen=True) MediaInfo`:
    - `container: Container`;
    - `video_codec: VideoCodec` (`BRAK` dla MP3), `audio_codec: AudioCodec | None`;
    - `width: int | None`, `height: int | None`, `rotation: int` (0/90/180/270);
    - `fps: Fraction | None`, `frame_count: int | None`, `duration_s: float`;
    - `bit_depth: int | None`;
    - metody `to_json() -> dict` i `from_json(dict) -> MediaInfo` (zapis w bazie);
  - `@dataclass(frozen=True) JobConfig`: `categories: frozenset[Category]`, `text_strict_mode: bool`, `language: Language`, `reporter_ids: tuple[int, ...]`, `mask_style: MaskStyle`, `audio_redaction: AudioRedaction`;
  - `@dataclass(frozen=True) Box(frame: int, x: int, y: int, w: int, h: int)`;
  - `@dataclass Track`: `category: TrackCategory`, `boxes: list[Box]`, `confidence: float`, `is_reporter: bool = False`, `needs_review: bool = False`, `enabled: bool = True`, `source: TrackSource = TrackSource.AUTO`;
  - `@dataclass Word`: `text: str`, `start_ms: int`, `end_ms: int`, `is_pii: bool = False`, `pii_type: str | None = None`, `redacted: bool = False`;
  - `@dataclass SpeechSegment`: `speaker: str`, `is_reporter: bool`, `start_ms: int`, `end_ms: int`, `words: list[Word]`;
  - `@dataclass AnalysisResult`: `tracks: list[Track]`, `segments: list[SpeechSegment]`;
  - `Progress = Callable[[float], None]` (wartość od 0 do 1).
- Produkuje `velum_engine.analyzers`:
  - `class VideoAnalyzer(Protocol)` z metodami `begin(info: MediaInfo, config: JobConfig) -> None`, `process(index: int, rgb: np.ndarray) -> None` (klatka `H×W×3 uint8`) i `finish() -> list[Track]`;
  - `class AudioAnalyzer(Protocol)` z metodą `analyze(source: BinaryIO, info: MediaInfo, config: JobConfig, progress: Progress) -> list[SpeechSegment]`;
  - `NullVideoAnalyzer` i `NullAudioAnalyzer` zwracające puste listy i zliczające wywołania (`frames_seen: int`, `calls: int`).

- [x] **Krok 1:** testy:
  - `test_media_info_json_roundtrip` (z `fps=Fraction(30000, 1001)`);
  - `test_enum_values_match_spec`: wartości enumów dosłownie jak w rozdz. 7.1, np. `[c.value for c in Category] == ["twarze", "tekst", "glos"]`; tak samo `TrackCategory`, `TrackSource`, `VideoCodec`, `AudioCodec`, `Container`, `Language`;
  - `test_null_analyzers_return_nothing`.
- [x] **Krok 2:** `uv run pytest engine/tests/test_contract.py -q` → FAIL (brak modułu).
- [x] **Krok 3:** implementacja, `uv lock` i `uv sync`.
- [x] **Krok 4:** → PASS.
- [x] **Krok 5:** commity: `build(engine): dodaj PyAV i numpy`, `feat(engine): dodaj kontrakt silnika i analizatory zastępcze`.

### Task 2: odczyt i walidacja mediów

**Pliki:**
- Utwórz: `engine/velum_engine/media.py`, `engine/velum_engine/testing.py`, `engine/tests/test_media.py`

**Interfejsy:**
- Konsumuje: `MediaInfo`, enumy z Task 1.
- Produkuje `velum_engine.testing.make_media(dst: BinaryIO | Path, *, fmt: str = "mp4", video: str | None = "libx264", audio: str | None = "aac", width: int = 1280, height: int = 720, fps: Fraction = Fraction(25), frames: int = 25, pix_fmt: str = "yuv420p", rotation: int = 0, pts: list[int] | None = None, metadata: dict[str, str] | None = None, attached_pic: bool = False, audio_streams: int = 1, video_streams: int = 1, pattern: Callable[[int], np.ndarray] | None = None) -> None`:
  - generator materiałów testowych przez PyAV (lokalnie i w CI nie ma CLI `ffmpeg`);
  - `pattern(i)` zwraca klatkę RGB `H×W×3`; domyślnie szara z jasnym prostokątem przesuwanym o 4 px na klatkę;
  - `pts` pozwala zbudować materiał o zmiennej liczbie klatek na sekundę.
- Produkuje `velum_engine.media`:
  - `class MediaRejected(Exception)` z polami `code: str` i `message: str`. Kody i komunikaty (dosłownie):

    | `code` | `message` |
    |---|---|
    | `unreadable` | „Nie udało się odczytać pliku. Plik jest uszkodzony albo ma nieobsługiwany format.” |
    | `format` | „Nieobsługiwany format pliku. Dozwolone: MP4, MOV, MP3.” |
    | `no_video` | „Plik nie zawiera ścieżki obrazu.” |
    | `streams` | „Plik zawiera więcej niż jedną ścieżkę obrazu lub dźwięku.” |
    | `video_codec` | „Nieobsługiwany kodek obrazu ({nazwa}). Dozwolone: H.264, H.265.” |
    | `audio_codec` | „Nieobsługiwany kodek dźwięku ({nazwa}). Dozwolone: AAC w MP4 i MOV, MP3 w plikach MP3.” |
    | `resolution` | „Rozdzielczość {w}×{h} jest poza zakresem 720p–4K.” |
    | `duration` | „Materiał trwa {mm}:{ss}, a dozwolone jest najwyżej 30 min.” |

  - `probe(src: BinaryIO) -> MediaInfo`:
    - `av.open(src)`; każdy wyjątek PyAV daje `MediaRejected("unreadable")`;
    - format `mov,mp4,…` z tagiem `major_brand == "qt  "` to `MOV`, inny `major_brand` to `MP4`; format `mp3` to `MP3`; każdy inny format to `MediaRejected("format")`;
    - pomija strumienie z `disposition.attached_pic`;
    - `rotation` pochodzi z pierwszej zdekodowanej klatki (`frame.rotation`), znormalizowany do 0/90/180/270;
    - `frame_count` = `stream.frames`, a gdy 0, to `round(duration_s * fps)`;
    - `bit_depth` z formatu pikseli;
    - na końcu `src.seek(0)`.
  - `validate(info: MediaInfo) -> None`: rzuca `MediaRejected` według reguł z sekcji „Decyzje zakresu” (krótszy bok 720–2160, dłuższy 1280–3840, `round(duration_s) > 1800` → `duration`).
  - Liczba ścieżek jest sprawdzana już w `probe`, bo `MediaInfo` jej nie przechowuje.
  - `EXTENSIONS: dict[Container, str] = {MP4: "mp4", MOV: "mov", MP3: "mp3"}`.

- [x] **Krok 1:** testy (`make_media` do `io.BytesIO`):
  - `test_probe_mp4_h264_aac`: `MP4`, `H264`, `AAC`, 1280×720, `fps == 25`, `frame_count == 25`;
  - `test_probe_mov_h265_4k` (T-13, 12 klatek 3840×2160 `libx265`, `fmt="mov"`): `MOV`, `H265`;
  - `test_probe_mp3_with_cover_art` (`fmt="mp3"`, `video=None`, `audio="libmp3lame"`, `attached_pic=True`): `MP3`, `video_codec == BRAK`, `width is None`;
  - `test_probe_reads_rotation` (`rotation=90`): `info.rotation == 90`, a `width`/`height` są wymiarami zapisanymi w strumieniu;
  - `test_probe_portrait_phone_video_is_valid` (720×1280): `validate` nie rzuca;
  - `test_avi_rejected` (T-03, `fmt="avi"`, `video="mpeg4"`): `code == "format"`;
  - `test_480p_rejected` (T-03, 854×480): `code == "resolution"`, komunikat zawiera „854×480”;
  - `test_31_minute_file_rejected` (T-03): `validate(replace(info, duration_s=1860.0))` → `code == "duration"`, komunikat zawiera „31:00”; `duration_s=1800.4` jest dopuszczalne;
  - `test_second_audio_stream_rejected` (`audio_streams=2`): `code == "streams"`;
  - `test_mp4_without_video_rejected` (`video=None`): `code == "no_video"`;
  - `test_garbage_rejected_as_unreadable`: 1 MiB losowych bajtów oraz prawidłowy MP4 (domyślnie `moov` na końcu) obcięty do połowy → `code == "unreadable"`;
  - `test_mpeg4_codec_in_mp4_rejected`: `code == "video_codec"`.
- [x] **Krok 2:** → FAIL.
- [x] **Krok 3:** implementacja `testing.py`, potem `media.py`.
- [x] **Krok 4:** `uv run pytest engine/tests -q` → PASS.
- [x] **Krok 5:** commity: `test(engine): dodaj generator materiałów testowych`, `feat(engine): dodaj odczyt parametrów materiału`, `feat(engine): odrzucaj materiał niezgodny z WF-05 z komunikatem`.

### Task 3: maski obrazu

**Pliki:**
- Utwórz: `engine/velum_engine/masks.py`, `engine/tests/test_masks.py`

**Interfejsy:**
- Konsumuje: `Box`, `MaskStyle`.
- Produkuje `velum_engine.masks`:
  - `MARGIN = 0.15`;
  - `Rect = tuple[int, int, int, int]` jako `(x0, y0, x1, y1)`, prawy i dolny brzeg wyłączne;
  - `expand(box: Box, width: int, height: int) -> Rect | None`: powiększa szerokość i wysokość o 15% wokół środka, przycina do kadru i wyrównuje `x0`/`y0` w dół, a `x1`/`y1` w górę do liczb parzystych; ramka całkowicie poza kadrem daje `None`;
  - `apply(planes: tuple[np.ndarray, np.ndarray, np.ndarray], rect: Rect, style: MaskStyle, object_h: int, bit_depth: int) -> None`:
    - modyfikuje w miejscu płaszczyzny Y, U, V obrazu 4:2:0 (U i V mają połowę wymiarów);
    - `WYPELNIENIE`: Y = `16 << (bit_depth - 8)`, U = V = `128 << (bit_depth - 8)`, czyli czerń;
    - `PIKSELIZACJA`: bok bloku `b = ceil(object_h / 5)` zaokrąglony w górę do parzystej; każdy blok Y (`b×b`) i U/V (`b/2×b/2`) przyjmuje średnią swoich wartości.

- [x] **Krok 1:** testy:
  - `test_expand_grows_15_percent`: `Box(0, 100, 100, 200, 100)` w kadrze 1920×1080 → `(84, 92, 316, 208)`;
  - `test_expand_clips_and_aligns_to_even`: ramka przy krawędzi kadru, wszystkie współrzędne parzyste i w kadrze;
  - `test_expand_outside_frame_returns_none`;
  - `test_fill_covers_whole_rect_and_nothing_else` (8 i 10 bitów);
  - `test_pixelation_block_at_least_one_fifth_of_object_height` (WF-17): `object_h = 50` → bloki 10×10 w Y, każdy jednolity;
  - `test_pixelation_destroys_detail`: losowy szum w prostokącie, po pikselizacji liczba unikalnych wartości Y ≤ liczbie bloków.
- [x] **Krok 2:** → FAIL.
- [x] **Krok 3:** implementacja.
- [x] **Krok 4:** → PASS.
- [x] **Krok 5:** commit: `feat(engine): dodaj maski z wypełnieniem i pikselizacją (WF-17)`.

### Task 4: pipeline — analiza i render

**Pliki:**
- Utwórz: `engine/velum_engine/pipeline.py`, `engine/tests/test_pipeline.py`

**Interfejsy:**
- Konsumuje: `MediaInfo`, `JobConfig`, `Track`, `AnalysisResult`, `VideoAnalyzer`, `AudioAnalyzer`, `Progress`, `masks.expand/apply`, `media.EXTENSIONS`.
- Produkuje `velum_engine.pipeline`:
  - `analyze(source: BinaryIO, info: MediaInfo, config: JobConfig, *, video: VideoAnalyzer, audio: AudioAnalyzer, progress: Progress) -> AnalysisResult`:
    - klatki są dekodowane i przekazywane do `video.process` (jako `rgb24`) tylko wtedy, gdy materiał ma obraz, a `config.categories` zawiera `TWARZE` lub `TEKST`;
    - `audio.analyze` jest wywoływane tylko przy `GLOS` i obecnym dźwięku;
    - `progress` dostaje rosnące wartości z zakresu [0, 1] (liczba klatek przez `frame_count`), a na końcu dokładnie 1.0;
    - `source.seek(0)` przed każdym przebiegiem.
  - `render(source: BinaryIO, info: MediaInfo, tracks: list[Track], style: MaskStyle, dst: Path, *, preset: str, progress: Progress) -> None`:
    - wyjście w formacie `info.container` (muxery `mp4`, `mov`, `mp3`);
    - obraz kodowany ponownie: `libx264` (CRF 18) dla H.264 albo `libx265` (CRF 20, tag `hvc1`) dla H.265;
    - `pix_fmt` `yuv420p` dla 8 bitów albo `yuv420p10le` powyżej 8 bitów; `time_base` i `pts` każdej klatki skopiowane z wejścia; `set_display_rotation(info.rotation)`;
    - maski z `tracks` o `enabled=True` nakładane na klatki z ich `Box.frame` (indeks liczony od 0 w kolejności dekodowania);
    - dźwięk kopiowany pakietami bez ponownego kodowania (`add_stream_from_template`);
    - brak metadanych globalnych, okładek, napisów i strumieni danych;
    - zapis do `dst.with_suffix(dst.suffix + ".part")`, a po powodzeniu `os.replace`; przy błędzie plik `.part` jest usuwany.

- [x] **Krok 1:** testy (materiały z `make_media`, źródło jako `BytesIO`):
  - `test_only_voice_category_skips_video_analysis` (T-04): `NullVideoAnalyzer.frames_seen == 0`, `NullAudioAnalyzer.calls == 1`;
  - `test_video_categories_feed_every_frame`: 25 klatek → `frames_seen == 25`;
  - `test_mp3_never_decodes_video`;
  - `test_progress_is_monotonic_and_ends_at_one`;
  - `test_render_keeps_container_codecs_resolution_and_frame_count` (T-13): MOV H.265 3840×2160, 12 klatek → wynik po `probe` ma te same `container`, `video_codec`, `audio_codec`, `width`, `height`, `frame_count`;
  - `test_render_keeps_timestamps_of_variable_frame_rate_video`: `pts=[0, 1000, 3000, 3500, …]` → lista `pts` wyniku identyczna;
  - `test_render_copies_audio_packets_unchanged`: bajty pakietów dźwięku wejścia i wyniku równe;
  - `test_render_masks_track_area` (WF-17): biały kadr, `Track` z ramką na klatkach 0–4 → średnia Y w powiększonej ramce < 30 na tych klatkach i > 200 poza nią oraz na klatce 5;
  - `test_disabled_track_is_not_masked`;
  - `test_render_strips_metadata_and_side_streams`: wejście z `metadata={"title": "Jan Kowalski", "location": "+50.06+019.94/"}` i okładką MP3 → wynik bez tych kluczy i bez strumienia obrazu w MP3;
  - `test_render_keeps_rotation`: `rotation=90` → `probe(wynik).rotation == 90`;
  - `test_render_keeps_10_bit_hevc`: wejście `yuv420p10le` → wynik `bit_depth == 10`;
  - `test_failed_render_leaves_no_partial_file`: źródło uszkodzone po nagłówku → wyjątek i brak plików w katalogu docelowym.
- [x] **Krok 2:** → FAIL.
- [x] **Krok 3:** implementacja `analyze`, potem `render`.
- [x] **Krok 4:** `uv run pytest engine/tests -q` → PASS.
- [x] **Krok 5:** commity: `feat(engine): dodaj analizę materiału z wybranymi kategoriami`, `feat(engine): renderuj wynik z maskami w parametrach wejścia`, `feat(engine): usuwaj metadane i strumienie poboczne z wyniku`.

### Task 5: sejf — zapis porcjami i odczyt z losowym dostępem

**Pliki:**
- Zmień: `backend/app/vault/stream.py`, `backend/app/vault/service.py`
- Test: `backend/tests/test_vault_stream.py`, `backend/tests/test_vault_service.py`

**Interfejsy:**
- Konsumuje: format pliku z M2 (`MAGIC`, `PREFIX_BYTES`, `CHUNK_SIZE`, `_nonce`, `_aad`).
- Produkuje w `app.vault.stream`:
  - `HEADER_BYTES = len(MAGIC) + PREFIX_BYTES`, `SEALED_CHUNK = CHUNK_SIZE + TAG_BYTES`;
  - `seal_chunk(key: bytes, prefix: bytes, aad_base: bytes, counter: int, last: bool, data: bytes) -> bytes`;
  - `plaintext_size(sealed_size: int) -> int`: rozmiar jawnej treści z rozmiaru pliku;
  - `class DecryptingReader(io.RawIOBase)`:
    - `__init__(key, aad_base, src: BinaryIO)`;
    - `readable()`, `seekable()` → `True`, `seek`, `tell`, `readinto`;
    - odszyfrowuje porcje na żądanie i trzyma w pamięci najwyżej jedną;
    - błędy formatu jak w `decrypt_stream`, w tym `VaultFormatError` przy obciętym pliku, wykrywany przy odczycie ostatniej porcji;
  - `encrypt_stream` i `decrypt_stream` przepisane na `seal_chunk` / `DecryptingReader` bez zmiany formatu: pliki z M2 czytają się dalej.
- Produkuje w `Vault`:
  - `original_reader(job_id) -> DecryptingReader` (VaultNotFoundError jak w `open_original`);
  - `seal(job_id, context: str, data: bytes) -> bytes` i `unseal(job_id, context: str, token: bytes) -> bytes` (bajt wersji `0x01`, nonce 12 B, AAD = `job_id.bytes + context`) dla danych pośrednich w bazie;
  - `adopt_original(job_id, wrapped_key: bytes, src_path: Path) -> VaultEntry`: tworzy `VaultEntry` z gotowym opakowanym kluczem, przenosi plik `os.replace` do `vault/<job_id>/original.enc` i ustawia `iv` (prefiks z nagłówka) oraz `auth_tag` (ostatnie 16 B pliku). Bez `commit`.

- [x] **Krok 1:** testy:
  - `test_reader_random_access`: 3,5 MiB, `seek` na 1 048 570 i `read(20)` przez granicę porcji daje właściwe bajty; `seek(0, SEEK_END) == 3,5 MiB`;
  - `test_reader_detects_truncation_at_chunk_boundary`: plik obcięty do 2 pełnych porcji → `VaultFormatError` przy odczycie końca;
  - `test_reader_works_with_pyav`: `make_media` → zaszyfrowany plik → `media.probe(vault.original_reader(id))` zwraca poprawne `MediaInfo`;
  - `test_m2_files_still_readable`: plik zapisany starym `encrypt_stream` odczytany przez `DecryptingReader`;
  - `test_seal_bound_to_job_and_context`: token zadania A nie otwiera się dla zadania B ani w innym kontekście (`InvalidTag`);
  - `test_shredded_job_intermediate_data_unreadable`: po `shred` `unseal` rzuca `VaultNotFoundError`.
- [x] **Krok 2:** → FAIL.
- [x] **Krok 3:** implementacja.
- [x] **Krok 4:** `uv run pytest backend/tests/test_vault_stream.py backend/tests/test_vault_service.py -q` → PASS.
- [x] **Krok 5:** commity: `refactor(vault): wydziel szyfrowanie pojedynczej porcji`, `feat(vault): dodaj odczyt oryginału z losowym dostępem`, `feat(vault): szyfruj dane pośrednie kluczem zadania`.

### Task 6: modele `Job` (pełny), `Upload`, `Track`, `SpeechSegment`, `ResultFile` i migracja 0003

**Pliki:**
- Zmień: `backend/app/models/job.py`, `backend/app/models/__init__.py`
- Utwórz: `backend/app/models/upload.py`, `backend/app/models/analysis.py`, `backend/app/models/result.py`, `backend/migrations/versions/0003_uploads_jobs_config_analysis.py`
- Test: `backend/tests/test_models_jobs.py`, `backend/tests/factories.py`

**Interfejsy:**
- Konsumuje: enumy z `velum_engine.contract` (typy kolumn PostgreSQL `ENUM` o nazwach `container`, `video_codec`, `audio_codec`, `category`, `language`, `mask_style`, `audio_redaction`, `track_category`, `track_source`).
- Produkuje kolumny `Job` dodane do pól z M2:
  - `batch_id: uuid | None` (indeks);
  - `source: str` (`String(255)`, nazwa pliku bez ścieżki);
  - `container`, `video_codec`, `audio_codec` (enumy, NULL dla transmisji);
  - `width`, `height`, `duration_s: int | None`;
  - `categories: list[Category]` (`ARRAY(category)`, CHECK `cardinality(categories) >= 1`);
  - `text_strict_mode: bool`, `language`, `reporter_ids: list[int]` (`ARRAY(Integer)`, domyślnie `{}`), `mask_style`, `audio_redaction`;
  - `media: dict | None` (JSONB, `MediaInfo.to_json()`);
  - `progress: float` (domyślnie 0, CHECK `0 <= progress <= 1`), `eta_s: int | None`, `error: str | None` (`String(255)`);
  - `attempt: int` (domyślnie 0), `heartbeat_at: datetime | None`.
  - Metoda `Job.config() -> JobConfig`.
- Produkuje `Upload` (tabela `uploads`):
  - `id` (uuid), `owner_id` (FK `users`, indeks), `filename` (`String(255)`);
  - `size_bytes`, `received_bytes` (`BigInteger`, CHECK `0 <= received_bytes <= size_bytes`, `size_bytes >= 1`);
  - `wrapped_key` (`LargeBinary`), `media` (JSONB lub NULL, ustawiane po udanej walidacji);
  - `created_at`, `updated_at` (indeks).
- Produkuje `Track` (tabela `tracks`): `id` (`BigInteger` PK), `job_id` (FK `jobs`, `ondelete=CASCADE`, indeks), `category`, `frames_enc` (`LargeBinary`), `confidence` (float), `is_reporter`, `needs_review`, `enabled` (bool), `source`.
- Produkuje `SpeechSegment` (tabela `speech_segments`): `id`, `job_id` (jak wyżej), `speaker` (`String(64)`), `is_reporter`, `start_ms`, `end_ms` (int, CHECK `start_ms <= end_ms`), `words_enc` (`LargeBinary`).
- Produkuje `ResultFile` (tabela `result_files`): `job_id` (PK, FK `jobs`), `path` (`String(512)`, względem `data_dir`), `filename` (`String(255)`), `container`, `video_codec`, `audio_codec`, `size_bytes` (`BigInteger`), `created_at`.
- Migracja 0003:
  - kolumny `NOT NULL` dodaje z `server_default` (`source` = `''`, `categories` = `{twarze,tekst,glos}`, `text_strict_mode` = `false`, `language` = `auto`, `mask_style` = `wypelnienie`, `audio_redaction` = `bip`, `progress` = 0, `attempt` = 0), a potem usuwa domyślne wartości tam, gdzie model ich nie ma;
  - wartości enumów wpisane na sztywno, bez importu stałych z kodu (uwaga z przeglądu M2).
- `factories.make_job` przyjmuje dodatkowo `**fields` i ustawia rozsądne wartości domyślne pól mediów: MP4, H264, AAC, 1280×720, 10 s, wszystkie kategorie.

- [x] **Krok 1:** testy:
  - `test_models_match_migrations` (istniejący, w `test_models.py`) obejmuje nowe tabele;
  - `test_job_requires_at_least_one_category`: `categories=[]` → `IntegrityError`;
  - `test_tracks_deleted_with_job_cascade`;
  - `test_upload_received_cannot_exceed_size`;
  - `test_job_config_roundtrip`: `job.config()` zwraca `JobConfig` z tymi samymi wartościami;
  - `test_migration_0003_downgrade_and_upgrade`: `downgrade 0002`, potem `upgrade head` bez błędów.
- [x] **Krok 2:** → FAIL.
- [x] **Krok 3:** implementacja modeli i migracji.
- [x] **Krok 4:** `uv run pytest -q` → PASS.
- [x] **Krok 5:** commity: `feat(backend): dodaj konfigurację i parametry materiału do zadania`, `feat(backend): dodaj modele uploadu, wyników analizy i pliku wynikowego`, `feat(backend): dodaj migrację uploadów, konfiguracji zadań i wyników analizy`.

### Task 7: zapis wyników analizy i ich usuwanie po retencji

**Pliki:**
- Utwórz: `backend/app/analysis_store.py`, `backend/tests/test_analysis_store.py`
- Zmień: `backend/app/retention.py` (rejestracja hooka przy imporcie `app.analysis_store` z `app.tasks`)

**Interfejsy:**
- Konsumuje: `Vault.seal/unseal`, `Track`/`SpeechSegment` (model i kontrakt), `retention.PURGE_HOOKS`.
- Produkuje `app.analysis_store`:
  - `save_result(db: Session, vault: Vault, job_id: uuid.UUID, result: AnalysisResult) -> None`: najpierw usuwa istniejące wiersze zadania (ponowna analiza), potem zapisuje nowe; `frames_enc = vault.seal(job_id, "tracks.frames", json([[frame, x, y, w, h], …]))`, `words_enc = vault.seal(job_id, "speech_segments.words", json([...]))`; bez `commit`;
  - `load_tracks(db, vault, job_id) -> list[contract.Track]` i `load_segments(db, vault, job_id) -> list[contract.SpeechSegment]` (w kolejności `id`);
  - `purge(db: Session, job_id: uuid.UUID) -> None`: `DELETE` z `tracks` i `speech_segments`; dopisany do `PURGE_HOOKS` przy imporcie modułu.

- [x] **Krok 1:** testy:
  - `test_save_and_load_roundtrip` (2 ścieżki, 1 segment z 3 słowami, w tym `is_pii=True`);
  - `test_frames_and_words_not_stored_in_plaintext`: surowe `frames_enc`/`words_enc` nie zawierają tekstu słowa ani współrzędnych w JSON;
  - `test_resave_replaces_previous_result`;
  - `test_retention_sweep_deletes_tracks_and_transcript` (T-18): zatwierdzone zadanie z wynikami, `sweep` po terminie → 0 wierszy w `tracks` i `speech_segments`, `Job` zostaje.
- [x] **Krok 2:** → FAIL.
- [x] **Krok 3:** implementacja.
- [x] **Krok 4:** → PASS.
- [x] **Krok 5:** commity: `feat(backend): zapisuj wyniki analizy zaszyfrowane kluczem zadania`, `feat(retention): usuwaj ścieżki obiektów i transkrypcję po upływie retencji`.

### Task 8: wznawialny upload porcjami

**Pliki:**
- Utwórz: `backend/app/uploads.py` (usługa), `backend/app/api/uploads.py`, `backend/tests/test_uploads_service.py`, `backend/tests/test_uploads_api.py`
- Zmień: `backend/app/config.py`, `backend/app/main.py`, `backend/app/audit.py`, `backend/app/retention.py`, `backend/app/vault/service.py` (`sweep_orphans` obejmuje też `root / "uploads"`)

**Interfejsy:**
- Konsumuje: `KeyProvider.wrap/unwrap`, `stream.seal_chunk/DecryptingReader/HEADER_BYTES/SEALED_CHUNK`, `media.probe/validate/MediaRejected`, `Upload`.
- Produkuje `Settings`:
  - `max_upload_bytes: int = 32 * 1024**3`;
  - `upload_chunk_bytes: int = 8 * 1024**2` (wielokrotność `CHUNK_SIZE`, sprawdzane przy starcie);
  - `max_open_uploads: int = 20`.
- Produkuje `app.uploads`:
  - `ALLOWED_EXTENSIONS = {".mp4", ".mov", ".mp3"}`;
  - `UPLOAD_TTL = timedelta(hours=24)`;
  - `class UploadError(Exception)` z polami `status: int` i `message: str`;
  - `class UploadStore(db, keys, root)` z plikiem `root / "uploads" / <id> / "original.enc.part"`:
    - `create(owner: User, filename: str, size: int) -> Upload`:
      - nazwa bez katalogów (`PurePath(filename).name`), 1–255 znaków;
      - rozszerzenie spoza listy → 422 „Nieobsługiwany format pliku. Dozwolone: MP4, MOV, MP3.”;
      - `size` od 1 do `max_upload_bytes` → inaczej 413 „Plik jest za duży”;
      - więcej niż `max_open_uploads` niedokończonych uploadów użytkownika → 429 „Za dużo rozpoczętych wysyłek”;
      - zapisuje nagłówek `MAGIC + prefix`.
    - `append(upload_id: uuid, owner: User, offset: int, data: bytes) -> Upload`:
      - blokuje wiersz `FOR UPDATE`;
      - `offset != received_bytes` → 409 z bieżącym przesunięciem w komunikacie;
      - porcja niewyrównana (`len(data) % CHUNK_SIZE != 0`, chyba że kończy plik) albo wychodząca poza `size` → 422;
      - przed zapisem przycina plik do `HEADER_BYTES + (received_bytes // CHUNK_SIZE) * SEALED_CHUNK` (resztka po przerwanym zapisie);
      - każdą porcję 1 MiB szyfruje `seal_chunk` z `counter = pozycja // CHUNK_SIZE`, `last = koniec pliku`;
      - `fsync`, potem `received_bytes` i `updated_at`, potem `commit`.
    - `complete(upload_id, owner) -> MediaInfo`:
      - `received_bytes < size_bytes` → 409 „Plik nie został wysłany w całości”;
      - `probe` i `validate` na `DecryptingReader`;
      - `MediaRejected` → upload usuwany (`discard`), wpis audytu `upload.rejected` z `details={"code": …}`, `UploadError(422, message)`;
      - sukces → `upload.media = info.to_json()`.
    - `get(upload_id, owner) -> Upload`: cudzy lub nieistniejący upload → 404 „Nie znaleziono wysyłki”.
    - `discard(upload: Upload) -> None`: usuwa wiersz (`commit`), potem katalog.
    - `promote(upload: Upload, vault: Vault) -> None`: `vault.adopt_original(upload.id, upload.wrapped_key, plik)` z plikiem przemianowanym z `.part`, potem usuwa wiersz `Upload`. Bez `commit`; po błędzie `commit` wołający przenosi plik z powrotem.
    - `sweep_stale(now) -> int`: usuwa uploady z `updated_at <= now - UPLOAD_TTL`, każdy w osobnej transakcji (`SKIP LOCKED`).
- `retention.SweepReport` dostaje pole `uploads_removed: int`, a `sweep` wywołuje `sweep_stale`.
- Produkuje API `/api/uploads` (role `operator`, `redaktor`; inne → 403):
  - `POST /api/uploads` `{filename, size}` → 201 `{id, chunk_bytes, received: 0}`; audyt `upload.created` z `details={"size": size}`;
  - `GET /api/uploads/{id}` → `{id, filename, size, received, complete: bool, media: {...} | null}` (wznowienie);
  - `PUT /api/uploads/{id}`:
    - nagłówek `Upload-Offset`, treść `application/octet-stream`;
    - `Content-Length` większy niż `upload_chunk_bytes` → 413;
    - endpoint `async`: czyta treść, potem wywołuje `append` przez `run_in_threadpool`;
    - odpowiedź 200 `{received}`;
  - `POST /api/uploads/{id}/complete` → 200 `{media}` albo 422 `{detail}`;
  - `DELETE /api/uploads/{id}` → 204 (`discard`).

- [x] **Krok 1:** testy usługi (`db`, `tmp_path`, `make_media`):
  - `test_chunked_upload_is_encrypted_on_arrival`: po dwóch porcjach w katalogu uploadu nie ma fragmentu jawnych danych, a pliki mają tylko końcówkę `.enc.part`;
  - `test_resume_after_interrupted_write`: dopisany do pliku niepełny fragment porcji (symulacja przerwanego zapisu), `append` od `received_bytes` odcina go i plik się odszyfrowuje;
  - `test_wrong_offset_conflict`;
  - `test_unaligned_chunk_rejected`;
  - `test_complete_valid_mp4_stores_media`;
  - `test_complete_avi_rejects_and_shreds` (T-03): 422 z komunikatem `format`, brak wiersza i katalogu, wpis audytu `upload.rejected`;
  - `test_complete_garbage_returns_422`: losowe bajty jako `.mp4` → 422 z komunikatem `unreadable`, nie 500;
  - `test_stale_upload_removed_after_24h` (`frozen_clock`);
  - `test_promote_moves_file_into_vault`: po `promote` `vault.original_reader(job.id)` zwraca te same bajty, a katalog uploadu nie istnieje.
- [x] **Krok 2:** testy API (`client`, `log_in`):
  - `test_upload_flow_with_resume`: create, 1 porcja, `GET` pokazuje `received`, druga porcja, `complete` → 200;
  - `test_other_user_cannot_touch_upload` → 404;
  - `test_iod_cannot_upload` → 403;
  - `test_chunk_too_large` → 413;
  - `test_concurrent_append_same_offset`: dwa wątki z tym samym `offset` → jeden 200, drugi 409;
  - `test_extension_rejected_before_upload` (`nagranie.avi`) → 422.
- [x] **Krok 3:** → FAIL.
- [x] **Krok 4:** implementacja usługi, potem API.
- [x] **Krok 5:** `uv run pytest -q` → PASS.
- [x] **Krok 6:** commity: `feat(uploads): szyfruj wysyłane porcje przy odbiorze`, `feat(uploads): waliduj wgrany plik i odrzucaj go z komunikatem`, `feat(api): dodaj wznawialny upload porcjami`, `feat(retention): usuwaj porzucone wysyłki po 24 h`.

### Task 9: tworzenie zadań i partii, odczyt zadań

**Pliki:**
- Utwórz: `backend/app/api/jobs.py`, `backend/tests/test_jobs_api.py`
- Zmień: `backend/app/main.py`, `backend/app/audit.py`

**Interfejsy:**
- Konsumuje: `UploadStore.get/promote`, `retention.validate_job_retention`, `get_settings_row`, `Job`, `MediaInfo`.
- Produkuje `app/processing.py` z `enqueue_analysis(job_id: uuid.UUID, attempt: int) -> None` (`celery_app.send_task("velum.jobs.analyze", args=[str(job_id), attempt])`, samo zadanie powstaje w Task 10) oraz zależność `app.api.jobs.get_enqueue`, którą testy podmieniają na zapis do listy.
- Produkuje `POST /api/jobs` (role `operator`, `redaktor`):
  - treść: `{upload_ids: list[UUID]` (1–10, bez powtórzeń), `categories: list[Category]` (domyślnie wszystkie, ≥ 1, bez powtórzeń), `text_strict_mode = false`, `language = "auto"`, `reporter_ids: list[int] = []`, `retention_s: int | None` (domyślnie z ustawień), `mask_style = "wypelnienie"`, `audio_redaction = "bip"}`;
  - błędy całego żądania (422):
    - retencja spoza zakresu (komunikat z `validate_job_retention`);
    - niepuste `reporter_ids` → „Nieznany profil reportera”;
  - dla każdego uploadu osobno:
    - nie istnieje, cudzy albo bez `media` → błąd pliku „Plik nie został wgrany ani sprawdzony”;
    - MP3, gdy `categories` nie zawiera `glos` → błąd pliku „Dla pliku MP3 dostępna jest tylko kategoria Głos”;
    - MP3 w pozostałych przypadkach dostaje `categories = [glos]`;
    - poprawny plik → `Job(id=upload.id, status=W_KOLEJCE, attempt=1, …)`, `promote`, `commit`, po `commit` kolejkowanie analizy; wpis audytu `job.created` z `details={"batch_id", "container", "categories"}`;
  - `batch_id`: nowy UUID, gdy `len(upload_ids) > 1`, inaczej `null`;
  - odpowiedź 200: `{"batch_id": …, "results": [{"upload_id", "job_id" | null, "error" | null}]}` w kolejności żądania.
- Produkuje `GET /api/jobs`:
  - parametry `limit ≤ 100`, `offset`, `status`, `batch_id`;
  - `operator` widzi swoje zadania, `redaktor` wszystkie, inne role → 403;
  - odpowiedź `{"items", "total"}`, sortowanie od najnowszych.
- Produkuje `GET /api/jobs/{id}`:
  - zwraca `JobOut` (pola konfiguracji i mediów, `status`, `progress`, `eta_s`, `error`, znaczniki czasu, `result: {filename, size_bytes} | null`);
  - cudze zadanie operatora → 404 „Nie znaleziono zadania”.

- [x] **Krok 1:** testy:
  - `test_batch_with_avi_and_two_valid_files` (T-22): partia z uploadem AVI odrzuconym już przy `complete` oraz dwoma poprawnymi plikami (MP4, MOV) → 2 zadania z tym samym `batch_id`, a dla AVI błąd w `results`;
  - `test_single_file_has_no_batch`;
  - `test_eleven_files_rejected` → 422;
  - `test_mp3_gets_voice_only` (WF-08) oraz `test_mp3_without_voice_category_rejected_per_file`;
  - `test_retention_above_admin_max_rejected` (WF-10);
  - `test_default_retention_from_settings`;
  - `test_reporter_ids_rejected_until_profiles_exist`;
  - `test_cannot_use_someone_elses_upload`;
  - `test_operator_sees_only_own_jobs`, `test_redaktor_sees_all_jobs`;
  - `test_job_creation_is_audited_without_filename`: `details` nie zawiera nazwy pliku;
  - `test_analysis_enqueued_after_commit`: podmieniona kolejka dostała `(job_id, 1)`.
- [x] **Krok 2:** → FAIL.
- [x] **Krok 3:** implementacja.
- [x] **Krok 4:** → PASS.
- [x] **Krok 5:** commity: `feat(api): twórz zadania i partie z wgranych plików`, `feat(api): dodaj listę i szczegóły zadań`.

### Task 10: przetwarzanie w workerze — kolejki, postęp, ponawianie

**Pliki:**
- Utwórz: `backend/tests/test_processing.py`
- Zmień: `backend/app/processing.py`, `backend/app/worker.py`, `backend/app/tasks.py`, `backend/app/config.py`, `backend/app/audit.py`, `backend/tests/test_worker.py`

**Interfejsy:**
- Konsumuje: `pipeline.analyze`, `NullVideoAnalyzer`/`NullAudioAnalyzer`, `Vault.original_reader`, `analysis_store.save_result`, `jobs.mark_analyzed`.
- Produkuje `Settings`: `job_stale_s: int = 300`, `job_max_attempts: int = 3`, `encoder_preset: str = "fast"`.
- Produkuje `app.processing`:
  - `class Superseded(Exception)`: próba nie jest już aktualna;
  - `ANALYZERS: Callable[[], tuple[VideoAnalyzer, AudioAnalyzer]]`, w M3 zwraca analizatory zastępcze, a M4/M5 je podmienią;
  - `run_analysis(db: Session, vault: Vault, job_id: uuid.UUID, attempt: int) -> None`:
    1. blokuje zadanie (`FOR UPDATE`); gdy `job.attempt != attempt` albo status inny niż `w_kolejce`/`analiza`, kończy bez zmian;
    2. ustawia `analiza`, `heartbeat_at`, `progress = 0` i robi `commit`;
    3. wywołuje `pipeline.analyze` z callbackiem postępu, który najwyżej co 2 s zapisuje `progress`, `eta_s` (z tempa od startu) i `heartbeat_at` instrukcją `UPDATE … WHERE id = :id AND attempt = :attempt` w osobnej transakcji, a przy 0 zmienionych wierszach rzuca `Superseded`;
    4. `save_result`, `mark_analyzed`, `progress = 1`, `eta_s = None`, wpis audytu `job.analyzed`, `commit`;
    5. `Superseded` kończy bez zmian;
    6. każdy inny wyjątek daje `blad` z `error = "Błąd przetwarzania materiału"`, wpis audytu `job.failed` (`details={"stage": "analysis"}`) i log z wyjątkiem.
  - `watchdog(db: Session, now: datetime) -> list[tuple[uuid.UUID, int, str]]`:
    - dla zadań `analiza` lub `eksport` z `heartbeat_at <= now - job_stale_s` zwiększa `attempt`;
    - zadań `w_kolejce` i `zatwierdzone` nie rusza: mogą legalnie czekać w kolejce za trzema długimi analizami, a utratę wiadomości chroni AOF Redis;
    - gdy `attempt > job_max_attempts`, ustawia `blad` (wpis audytu `job.failed`, `details={"stage": …, "reason": "attempts"}`);
    - zwraca listę `(job_id, attempt, "analysis" | "render")` do ponownego zakolejkowania; `SKIP LOCKED`.
  - `enqueue_render(job_id, attempt)` obok `enqueue_analysis` z Task 9.
- Produkuje w `app.worker`:
  - `task_routes = {"velum.jobs.*": {"queue": "processing"}, "velum.retention.*": {"queue": "maintenance"}, "velum.maintenance.*": {"queue": "maintenance"}}`;
  - `beat_schedule`:
    - `retention-sweep` co 30 s z `options={"expires": 25}`;
    - `jobs-watchdog` (`velum.maintenance.watchdog`) co 60 s z `options={"expires": 55}`.
- Produkuje w `app.tasks`:
  - `velum.jobs.analyze(job_id: str, attempt: int)`;
  - `velum.maintenance.watchdog()`: wywołuje `watchdog` i kolejkuje zwrócone zadania.

- [x] **Krok 1:** testy (`db`, `frozen_clock`, `tmp_path`, zadanie z sejfem utworzonym z `make_media`):
  - `test_analysis_moves_job_to_review` (WF-23): status `do_przegladu`, `analyzed_at` ustawione, `progress == 1`;
  - `test_progress_and_eta_are_reported` (WF-11): podmieniony analizator wideo przesuwa `frozen_clock` o 3 s na klatkę; w trakcie (odczyt z drugiej sesji) `0 < progress < 1` i `eta_s > 0`;
  - `test_stale_attempt_does_nothing`: `attempt=1`, gdy zadanie ma `attempt=2` → brak zmian;
  - `test_superseded_during_analysis_stops_without_saving`: w trakcie analizy inna sesja zwiększa `attempt` → brak `tracks`, status bez zmian;
  - `test_failure_marks_job_as_error`: uszkodzony plik w sejfie → `blad`, wpis audytu `job.failed`;
  - `test_watchdog_requeues_stale_analysis` (NF-19): `heartbeat_at` sprzed 6 min → `attempt` + 1 i wpis do ponownego zakolejkowania; świeży heartbeat → pominięty;
  - `test_watchdog_gives_up_after_max_attempts`;
  - `test_watchdog_ignores_queued_jobs`: zadanie `w_kolejce` sprzed godziny → bez zmian;
  - `test_requeued_analysis_replaces_partial_results`: po ponownej analizie wyniki nie są zdublowane;
  - `test_routes_and_beat_schedule` (w `test_worker.py`): trasy kolejek, `expires` i interwały.
- [x] **Krok 2:** → FAIL.
- [x] **Krok 3:** implementacja.
- [x] **Krok 4:** `uv run pytest -q` → PASS.
- [x] **Krok 5:** commity: `feat(worker): rozdziel kolejki przetwarzania i zadań porządkowych`, `feat(processing): analizuj materiał z postępem i przewidywanym czasem`, `feat(processing): ponawiaj zadania przerwane awarią workera`.

### Task 11: zatwierdzenie, odrzucenie, render i pobieranie wyniku

**Pliki:**
- Zmień: `backend/app/api/jobs.py`, `backend/app/processing.py`, `backend/app/tasks.py`, `backend/app/audit.py`
- Test: `backend/tests/test_review_api.py`, `backend/tests/test_render.py`

**Interfejsy:**
- Konsumuje: `jobs.approve/reject`, `pipeline.render`, `analysis_store.load_tracks`, `ResultFile`, `media.EXTENSIONS`, `Settings.encoder_preset`.
- Zależność: `tzdata` w `backend/pyproject.toml`, bo `zoneinfo.ZoneInfo("Europe/Warsaw")` na Windows i w obrazie `slim` nie ma systemowej bazy stref.
- Produkuje API:
  - `POST /api/jobs/{id}/approve` (tylko `redaktor`, T-02):
    - stan inny niż `do_przegladu` → 409 „Niedozwolona zmiana stanu zadania”;
    - `approve`, `attempt += 1`, wpis audytu `job.approved`, `commit`, potem `enqueue_render`;
    - 200 `JobOut`;
  - `POST /api/jobs/{id}/reject` (tylko `redaktor`, WF-27): `reject`, wpis audytu `job.rejected`, bez renderu;
  - `GET /api/jobs/{id}/result` (właściciel albo `redaktor`):
    - `FileResponse` z `filename = f"{stem}_anon_{RRRRMMDD}.{ext}"`, gdzie `stem` to nazwa źródła bez rozszerzenia, a data to dzień `ResultFile.created_at` w `Europe/Warsaw`;
    - brak wyniku → 404 „Wynik nie jest gotowy”;
  - `DELETE /api/jobs/{id}/result` (właściciel albo `redaktor`): usuwa plik i `ResultFile`, wpis audytu `result.deleted`, 204.
- Produkuje `processing.run_render(db, vault, job_id, attempt) -> None`:
  - claim jak w analizie: przyjmuje statusy `zatwierdzone` i `eksport`, ustawia `eksport`;
  - `pipeline.render` do `data_dir/results/<job_id>/<nazwa>`;
  - postęp i heartbeat jak w analizie;
  - na końcu `ResultFile`, `gotowe`, wpis audytu `job.exported`, `commit`;
  - błąd → `blad` (`stage = "render"`).
- Produkuje zadanie Celery `velum.jobs.render(job_id: str, attempt: int)`.

- [x] **Krok 1:** testy API:
  - `test_operator_cannot_approve` (T-02) → 403;
  - `test_export_impossible_before_approval` (WF-23): `GET /result` dla `do_przegladu` → 404;
  - `test_approve_enqueues_render_and_starts_retention`: `expires_at` ustawione, kolejka dostała render;
  - `test_approve_twice_conflict` → 409;
  - `test_reject_produces_no_result` (WF-27);
  - `test_result_download_name` (rozdz. 7.3): `wywiad_rynek_0312.mp4` → `Content-Disposition` zawiera `wywiad_rynek_0312_anon_20261206.mp4`;
  - `test_delete_result` → plik i wiersz usunięte, `Job` zostaje.
- [x] **Krok 2:** testy renderu:
  - `test_render_produces_same_parameters` (WF-26, T-13): MOV H.265 4K, 12 klatek, z jedną ścieżką maski → wynik `gotowe`, `probe` zgodne z wejściem, `ResultFile.size_bytes` równe rozmiarowi pliku;
  - `test_render_applies_saved_tracks`;
  - `test_unapproved_job_never_rendered` (NF-19): `run_render` dla `do_przegladu` nic nie robi;
  - `test_failed_render_leaves_no_result_file`.
- [x] **Krok 3:** → FAIL.
- [x] **Krok 4:** implementacja.
- [x] **Krok 5:** `uv run pytest -q` → PASS.
- [x] **Krok 6:** commity: `feat(api): dodaj zatwierdzanie i odrzucanie zadań przez redaktora`, `feat(processing): renderuj wynik po zatwierdzeniu`, `feat(api): dodaj pobieranie i usuwanie wyniku`.

### Task 12: wdrożenie i weryfikacja na działającym stosie

**Pliki:**
- Zmień: `docker-compose.yml`, `README.md`

**Interfejsy:**
- Produkuje:
  - `x-backend-env`: `VELUM_JOB_STALE_S: ${VELUM_JOB_STALE_S:-300}`;
  - `worker`: polecenie `celery -A app.worker worker -Q processing,celery --concurrency=3 --loglevel=info`;
  - nowa usługa `maintenance`:
    - ten sam obraz, `pull_policy: never`;
    - `celery -A app.worker worker -Q maintenance --concurrency=1 --loglevel=info`;
    - secret `velum_master_key` i wolumen `velum-data:/data`;
    - `stop_grace_period: 30s`;
  - README: sekcja „Wgrywanie materiału przez API” (kolejność wywołań uploadu, porcje 8 MiB wyrównane do 1 MiB, wznowienie przez `GET /api/uploads/{id}`), opis kolejek i watchdoga.

- [x] **Krok 1:** zmiany w compose i README.
- [x] **Krok 2:** weryfikacja na stosie (`docker compose up -d --build`, konto `redaktor` i `operator` utworzone przez API administratora). Skrypt `httpx` uruchomiony poza repo, z materiałami z `velum_engine.testing.make_media`:
  - upload MP4 porcjami z przerwaniem po pierwszej porcji i wznowieniem od `received` (WF-07);
  - partia: MP4 1080p, MOV H.265 4K (2 s) i AVI → AVI odrzucony przy `complete` z komunikatem, dwa zadania z jednym `batch_id` (T-22);
  - odpytywanie `GET /api/jobs/{id}` pokazuje `progress` i `eta_s`, a potem `do_przegladu` (WF-11);
  - `POST /approve` jako operator → 403 (T-02); jako redaktor → 200, potem `gotowe`;
  - pobrany wynik MOV: `probe` daje MOV, H.265, 3840×2160 i tę samą liczbę klatek (T-13);
  - `docker compose kill worker` w trakcie analizy dłuższego materiału, potem `docker compose up -d worker` → zadanie wraca do `analiza` i kończy się `do_przegladu` po upływie `job_stale_s` (na czas testu `VELUM_JOB_STALE_S=60`) (NF-19);
  - w logach `maintenance` co 30 s `velum.retention.sweep` także w czasie trwającej analizy;
  - na wolumenie `velum-data` żaden plik poza `results/` nie zawiera fragmentu jawnych danych materiału.
- [x] **Krok 3:** commity: `build: dodaj worker zadań porządkowych i kolejkę przetwarzania`, `docs: opisz wgrywanie materiału i przetwarzanie zadań`.

---

## Realizacja

### Zmiany względem planu

- **Kategorie zadania** są kolumną `varchar[]` z ograniczeniem `categories_known` (dozwolone tylko `twarze`, `tekst`, `glos`), a nie tablicą typu `ENUM category` (Task 6). Efekt jest ten sam, a migracja i porównanie z modelami są prostsze.
- **Osobny licznik prób etapu** (`Job.stage_attempt`, migracja 0004). `attempt` dalej rośnie przy każdym ponowieniu i zatwierdzeniu, ale limit `job_max_attempts` dotyczy prób bieżącego etapu: zatwierdzenie zaczyna render od pierwszej próby. Wcześniej oba etapy dzieliły jeden licznik, więc render dostawał dwie próby, a po jednym ponowieniu analizy żadnej (Task 10).
- **Watchdog wysyła ponownie zlecenia zadań czekających** (`w_kolejce`, `zatwierdzone`) dłużej niż `job_requeue_s` (domyślnie 3600 s, `VELUM_JOB_REQUEUE_S`), z tym samym numerem próby. Plan zakładał, że tych stanów nie rusza, ale wiadomość może zginąć między `commit` a wysłaniem do Redis. Duplikat jest pomijany przy przejęciu zadania.
- **Przejęcie zadania** (`claim`) przyjmuje tylko stany oczekiwania (`w_kolejce` dla analizy, `zatwierdzone` dla renderu), a nie także `analiza`/`eksport`. Ponownie dostarczona wiadomość trwającej próby jest pomijana; przerwaną próbę ponawia watchdog z nowym numerem, więc każda próba liczy się do limitu.
- **Blokada wiersza odświeża zadanie** (`populate_existing`). Bez tego sprawdzenie numeru próby po analizie lub renderze czytało wartość z mapy tożsamości sesji i nie wykrywało nowszej próby.
- **Retencja a eksport.** Oryginał zadania `zatwierdzone` lub `eksport` nie jest niszczony przed końcem renderu, nawet gdy termin minął. Błąd przetwarzania (`blad`) uruchamia retencję (`jobs.mark_failed`), żeby oryginał nie został bez końca.
- **Katalog wyniku:** `results/<id zadania>/<numer próby>/result.<rozszerzenie>` zamiast `results/<id zadania>/<nazwa>` (Task 11). Nazwa dla użytkownika trafia tylko do `ResultFile.filename` i `Content-Disposition`, więc długie i polskie nazwy źródła nie psują zapisu. Każda próba pisze i sprząta wyłącznie we własnym katalogu, a nowa próba usuwa tylko katalogi prób starszych. `DELETE /api/jobs/{id}/result` usuwa cały katalog zadania.
- **Wynik zachowuje znaczniki barw źródła** (`color_primaries`, `color_trc`, `colorspace`, `color_range`), np. HDR z telefonu.
- **Cofanie `promote`.** Plik przechodzi do sejfu przed `commit`, a katalog wysyłki jest usuwany dopiero po nim (`finish_promote`). Gdy `commit` się nie uda, `undo_promote` przenosi plik z powrotem, więc wysyłka zostaje kompletna i można z niej utworzyć zadanie ponownie (Task 8 i 9).
- **Dodatkowe wpisy audytu:** `upload.deleted` (`{"reason": "user"}` po `DELETE /api/uploads/{id}`, `{"reason": "expired"}` po 24 h bez aktywności) i `result.downloaded`. Bez nazwy pliku w `details`.
- **Limit wysyłek** (`max_open_uploads = 20`) obejmuje także wysyłki sprawdzone, z których nie utworzono jeszcze zadania, bo zajmują dysk tak samo jak niedokończone.
- **Walidacja WF-05 rozszerzona:**
  - obraz o nieparzystej szerokości lub wysokości jest odrzucany od razu (kod `odd_resolution`), bo kodery 4:2:0 nie zapiszą takiego wyniku;
  - każdy nieoczekiwany błąd odczytu pliku w `probe` daje `unreadable` (422), a nie błąd serwera. Nieprawidłowe UTF-8 w metadanych nie jest błędem (PyAV 19 dekoduje je z `surrogateescape`).
- **Postęp analizy jest dzielony na etapy.** Obraz i mowa dostają równe części skali, więc postęp nie cofa się przy przejściu do analizy mowy. Kontrakt `AudioAnalyzer.analyze` wymaga wywoływania `progress` co najmniej raz na kilkadziesiąt sekund, bo każde wywołanie odnawia znak życia (NF-19).
- **Lista zadań** pobiera pliki wynikowe całej strony jednym zapytaniem.
- **Nazwy testów.** Część testów ma inne nazwy niż w planie: `test_migration_matches_models` (zamiast `test_models_match_migrations`), `test_tracks_and_segments_deleted_with_job_cascade` (zamiast `test_tracks_deleted_with_job_cascade`), `test_seal_chunk_matches_stream_format` i `test_reader_random_access` (zgodność z formatem M2, zamiast `test_m2_files_still_readable`). Kolejkowanie po `commit` sprawdza `test_batch_with_avi_and_two_valid_files` (zamiast `test_analysis_enqueued_after_commit`).
- **Commity** nie odpowiadają dokładnie nazwom z planu (np. odczyt i walidacja mediów są w jednym commicie `feat(engine): dodaj odczyt parametrów materiału i walidację WF-05`).

### Poprawki po przeglądzie (2026-12-07)

Przegląd gałęzi przed scaleniem wykazał błędy w ponawianiu zadań i rozbieżności z planem; poprawki są w osobnych commitach:

- `fix(processing): licz limit ponowień osobno dla analizy i renderu`;
- `fix(processing): odświeżaj zadanie przy blokadzie wiersza przed sprawdzeniem próby`;
- `fix(processing): renderuj każdą próbę we własnym katalogu` (spóźniona próba mogła usunąć albo podmienić plik `.part` próby aktualnej);
- `fix(api): przywracaj wysyłkę, gdy nie uda się utworzyć z niej zadania`;
- `fix(audit): zapisuj usunięcie wysyłki i pobranie wyniku`;
- `refactor(vault): zapisz bajt wersji szyfrogramu jako widoczną sekwencję` (w kodzie był niewidoczny znak 0x01);
- `fix(engine): nie cofaj postępu przy przejściu do analizy mowy`;
- `fix(engine): odrzucaj jako nieczytelny plik, którego odczyt kończy się nieoczekiwanym błędem`;
- `fix(engine): odrzucaj materiał o nieparzystych wymiarach obrazu`;
- `fix(uploads): wliczaj sprawdzone, niewykorzystane wysyłki do limitu użytkownika`;
- `perf(api): pobieraj pliki wynikowe listy zadań jednym zapytaniem`;
- `build: przekazuj czas ponownego zlecania zadań do kontenerów`, `docs: opisz limity prób, ponowne zlecanie i katalogi prób renderu`.

### Weryfikacja (2026-12-07)

- `uv run pytest -q`: 404 testy zielone; `ruff check` i `ruff format --check` bez błędów. Frontend bez zmian w M3.
- Działający stos (`docker compose up -d --build` z nowym kluczem głównym i `VELUM_JOB_STALE_S=60`), konta `redaktor` i `operator` utworzone przez API administratora, skrypt `httpx` poza repozytorium z materiałami z `make_media` (obraz z szumem, żeby pliki miały realny rozmiar):
  - MP4 1080p (23 MB) wysłany porcjami z przerwaniem po pierwszej porcji: `GET /api/uploads/{id}` podaje `received = 1048576`, powtórzona porcja od przesunięcia 0 → 409, wznowienie od `received` kończy wysyłkę (WF-07);
  - plik AVI wysłany jako `nagranie.mp4` → `complete` zwraca 422 „Nieobsługiwany format pliku. Dozwolone: MP4, MOV, MP3.” i plik znika (T-03);
  - partia MP4 1080p, MOV H.265 4K (2 s, 127 MB) i odrzuconego AVI: dwa zadania z jednym `batch_id`, AVI z błędem „Plik nie został wgrany ani sprawdzony” (T-22);
  - odpytywanie `GET /api/jobs/{id}` pokazuje `analiza` z `progress = 0.27` i `eta_s = 5`, potem `do_przegladu` (WF-11);
  - `POST /approve` jako operator → 403 (T-02); jako redaktor → 200, oba zadania kończą się stanem `gotowe`;
  - `docker compose kill worker` w trakcie renderu MOV (`progress = 0.28`), potem `docker compose up -d worker`: watchdog zlecił render ponownie (`Ponawiam zadanie … (render, próba 3)`), zadanie przeszło `eksport → zatwierdzone → eksport → gotowe`; w bazie `attempt = 3`, `stage_attempt = 2`; wynik leży w `results/<id>/3/`, katalog przerwanej próby nie został (NF-19);
  - pobrany wynik MOV: `Content-Disposition: attachment; filename="ujecie_4k_anon_20261207.mov"`, `probe` daje MOV, H.265, AAC, 3840×2160, 50 klatek, tak jak wejście (T-13, rozdz. 7.3);
  - w logach `maintenance` `velum.retention.sweep` co 30 s przez cały czas analizy i renderu;
  - dziennik audytu: `upload.created` ×3, `upload.rejected` ×1, `job.created`, `job.analyzed`, `job.approved`, `job.exported` po ×2, `result.downloaded` ×1;
  - żaden plik na wolumenie `velum-data` poza `results/` (`uploads/`, `vault/`) nie zawiera 64-bajtowego fragmentu ze środka wgranych plików.
- Pierwsza próba `docker compose up -d worker` zaraz po `kill` zakończyła się błędem (kontener jeszcze się zamykał); ponowne wywołanie uruchomiło worker. To zachowanie Docker Compose, nie aplikacji.

## Do rozważenia później

1. **Znak życia zależy od wywołań `progress` (M4, M5).** Watchdog uznaje zadanie za przerwane po `VELUM_JOB_STALE_S` bez zapisu postępu. Analizator mowy, który przetwarza cały plik jednym wywołaniem modelu (np. faster-whisper bez podziału na fragmenty), zostanie ponowiony w trakcie pracy. Do wyboru: dzielić analizę na fragmenty z raportem postępu albo odnawiać `heartbeat_at` w osobnym wątku, dopóki proces żyje.
2. **Obrót obrazu a detektory (M4).** Analizator dostaje klatki w orientacji zapisanej w strumieniu, bez obrotu z `MediaInfo.rotation`, a ramki `Box` są w tych samych współrzędnych co render. Nagranie pionowe z telefonu trafi do detektora twarzy obrócone o 90°. M4 musi obracać klatki przed detekcją i przeliczać ramki z powrotem albo uczyć się na obróconych.
3. **Wagi etapów postępu.** Obraz i mowa mają po połowie skali, więc `eta_s` jest niedokładne, gdy jeden etap trwa dużo dłużej. Po M4 i M5 warto ważyć etapy zmierzonym czasem (np. proporcjonalnie do długości materiału i rozdzielczości).
4. **Miejsce na dysku.** Limit 20 wysyłek po 32 GiB na użytkownika nie chroni przed zapełnieniem wolumenu przez kilku użytkowników naraz. Warto sprawdzać wolne miejsce przy `POST /api/uploads` (zadeklarowany rozmiar) i dodać łączny limit na system.
5. **Wyniki nie podlegają retencji.** `results/` rośnie bez końca, a wynik usuwa tylko ręczne `DELETE /api/jobs/{id}/result`. Trzeba ustalić z klientem, czy wyniki mają termin usunięcia albo czy panel administratora (M6) ma je czyścić.
6. **Pobieranie wyniku przez odtwarzacz (M6).** `FileResponse` obsługuje zapytania `Range`, więc odtwarzacz w widoku przeglądu wyśle wiele żądań, a każde doda wpis `result.downloaded`. Podgląd w M6 potrzebuje osobnego punktu dostępu albo audytu tylko pełnego pobrania.
7. **Ponowienie zadania po błędzie.** Zadanie w stanie `blad` nie ma ścieżki „spróbuj ponownie”; użytkownik musi wysłać plik jeszcze raz, a oryginał znika po upływie retencji. Do rozważenia razem z interfejsem (M6).
8. **Długość zadań a `visibility_timeout`.** Redis zwraca niepotwierdzoną wiadomość do kolejki po 6 h. Render 30 min materiału 4K na CPU może trwać dłużej; wtedy wiadomość wróci w trakcie pracy, a druga kopia zostanie pominięta dopiero przy przejęciu. Działa poprawnie, ale warto zmierzyć czasy na serwerze referencyjnym (NF-08) i dopasować wartość.
9. **Wydajność pikselizacji.** `masks.apply` uśrednia bloki w pętli Pythona. Przy wielu obiektach w kadrze 4K może to być wąskie gardło renderu; po M4 zmierzyć i w razie potrzeby przepisać na operacje wektorowe numpy.
10. **Materiał 4:2:2 i 4:4:4.** Wejście z inną podpróbkowaniem chrominancji (np. HEVC 4:2:2 10-bit z kamer) jest przyjmowane, a wynik jest zapisywany w 4:2:0. Specyfikacja nie mówi o tym wprost; trzeba potwierdzić z klientem albo odrzucać taki materiał.
11. **Ponowne zlecenia przy długiej kolejce.** Przy trzech długich analizach zadania czekające dostają duplikat zlecenia co `job_requeue_s`. Duplikaty są pomijane, ale zajmują kolejkę; można je ograniczyć, sprawdzając przed wysłaniem, czy wiadomość zadania nadal jest w Redis.
