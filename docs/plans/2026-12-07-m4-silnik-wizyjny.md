# M4: silnik wizyjny — plan implementacji

> **Dla agentów:** wymagany sub-skill: superpowers:subagent-driven-development (zalecany) lub superpowers:executing-plans. Kroki używają checkboxów (`- [ ]`) do śledzenia postępu.

**Cel:** analiza materiału wideo znajduje twarze, tablice rejestracyjne i tekst z danymi osobowymi w każdej klatce, śledzi je między klatkami i zamienia w ścieżki (`Track`), które render z M3 maskuje. Twarze dopasowane do profilu reportera zostają odsłonięte, a niepewne dopasowania są maskowane i oznaczane do sprawdzenia. Administrator zakłada profile reporterów z co najmniej 3 zdjęć; przechowywane są tylko zaszyfrowane wektory cech.

**Architektura:**
- **Pakiet `velum_engine.vision`** implementuje protokół `VideoAnalyzer` z M3. Każdy detektor jest osobną klasą z metodą `detect(bgr) -> list[Detection]`. `VisionAnalyzer` dostaje fabryki detektorów, więc testy logiki działają na atrapach, a testy z prawdziwymi modelami są osobne (znacznik `models`).
- **Gotowe modele (zasada projektu):**
  - twarze: SCRFD + ArcFace z pakietu `buffalo_l` przez `insightface` (`FaceAnalysis`);
  - tablice: YOLOv9 `yolo-v9-s-608-license-plate-end2end` przez `open-image-models` (ONNX);
  - tekst: modele PaddleOCR (PP-OCRv6) przez `rapidocr` na onnxruntime, z ramkami pojedynczych słów;
  - śledzenie: ByteTrack z pakietu `trackers`;
  - dane osobowe w tekście: spaCy `pl_core_news_sm` i `en_core_web_sm` oraz reguły.
- **Wspólny moduł `velum_engine.pii`** wykrywa dane osobowe w ciągu słów. M4 używa go na tekście z OCR, a M5 użyje go na transkrypcji.
- **Profile reporterów w backendzie:** encja `ReporterProfile`, API administratora i szyfrowanie wektorów kluczem wyprowadzonym z klucza głównego. Analiza dostaje wektory przez nowe pole kontraktu `JobConfig.reporters`.

**Tech stack:** onnxruntime, insightface, open-image-models, rapidocr, trackers (ByteTrack), opencv-python, spaCy 3.8 z modelami pl/en, numpy, FastAPI, SQLAlchemy + Alembic.

**Specyfikacja:** dokumentacja wymagań zespołu (poza repo).
- **Wymagania:** WF-12, WF-13, WF-14, WF-15, WF-16, WF-17 (z M3, tu dopięcie), WF-09 (wybór profilu), WF-42 (profile, część twarzowa), NF-01, NF-02, NF-03, NF-06, NF-23.
- **Rozdziały:** 7.1 (`Track`), 7.2 (kategoria wyłączona nie jest analizowana; niepewne dopasowanie → maska i `needs_review`), 11 (ryzyka: błędne rozpoznanie reportera), 14 (technologie).
- **Testy akceptacyjne:** T-05, T-06; T-07 i T-08 (pomiary czułości) mają w M4 testy dymne, a pomiar na zbiorze testowym jest w M9.
- **Wcześniejsze dokumenty:** roadmapa `docs/plans/2026-12-04-roadmapa.md` oraz sekcja „Do rozważenia później” planu M3:
  - pkt 1: znak życia płynie tylko przez `progress`; pipeline raportuje go po każdej klatce, więc `process` musi trwać najwyżej kilkadziesiąt sekund (docstring `VideoAnalyzer`), a `finish` nie może liczyć niczego ciężkiego;
  - pkt 2: obrót klatek (Task 2);
  - pkt 3: obraz i mowa mają po połowie skali postępu (`_Phases` w pipeline), więc testy postępu analizatora obrazu sprawdzają wzrost, a nie konkretne wartości;
  - pkt 8: analiza 30 min na CPU z `VELUM_VISION_STRIDE=1` przekroczy 6 h `visibility_timeout`; duplikat wiadomości jest pomijany przy przejęciu, więc nic nie zmieniamy, ale e2e idzie z większym krokiem.

## Decyzje zakresu i odstępstwa od specyfikacji

- **Biblioteki zamiast „gołego” PaddleOCR i Ultralytics.**
  - `rapidocr` uruchamia modele PaddleOCR przez onnxruntime, bez PaddlePaddle. Te same modele co w rozdz. 14, ale jeden silnik wykonawczy dla wszystkich detektorów. Sprawdzone: poprawnie czyta polskie znaki i zwraca ramki słów.
  - Tablice: detektor YOLO wytrenowany na tablicach z `open-image-models` (MIT), bo YOLO z COCO nie zna klasy „tablica”. Model `t-640` nie wykrył syntetycznej polskiej tablicy, `s-608` tak (pewność 0,40), więc używamy `s-608`. Fabryka `create_detector` (klasa `LicensePlateDetector` jest przestarzała).
  - ByteTrack z pakietu `trackers` (Apache-2.0), bo z `supervision` 0.33 go usunięto.
- **Klatki są obracane do pionu przed detekcją.** `MediaInfo.rotation` dotyczy wyświetlania, a dekoder zwraca klatki w orientacji zapisu. Detektory twarzy i OCR wymagają pionu, więc analizator obraca klatkę, a ramki przelicza z powrotem na układ zapisu, którego używa render.
- **Rozmiar wejścia detektora twarzy to 1280 px.** WF-12 wymaga twarzy od 24 px w 1080p. Przy wejściu 640 taka twarz miałaby 8 px, poniżej możliwości SCRFD, a przy 1280 ma 16 px. Ta sama wartość wystarcza dla 4K, gdzie twarz z 1080p ma 48 px.
- **Krok analizy `VELUM_VISION_STRIDE`, domyślnie 1, czyli każda klatka (WF-12).**
  - Większa wartość to kompromis na CPU, bo zespół nie ma GPU: na 1080p jedna klatka to ok. 1,3 s twarzy i 1,4 s OCR.
  - Luki między próbkami wypełnia interpolacja śledzenia, a każda ścieżka jest dodatkowo przedłużona o `stride − 1` klatek na obu końcach, żeby obiekt nie był odsłonięty między próbkami.
  - Pomiary skuteczności (M9) muszą iść z wartością 1.
- **Zasada ostrożności przy śledzeniu.**
  - Każda detekcja powyżej progu trafia do maski, także gdy ByteTrack jej nie potwierdził: pierwsza klatka nowego obiektu ma `tracker_id = −1`, a obiekt o niskiej pewności nigdy nie zakłada ścieżki. Taka detekcja staje się ścieżką jednoklatkową.
  - Luki do 1 s w ścieżce są interpolowane liniowo (WF-13). Po dłuższej luce ByteTrack zakłada nową ścieżkę.
- **Rozpoznanie reportera (WF-14, NF-06).**
  - Ścieżka twarzy zbiera do 10 wektorów ArcFace z klatek o najwyższej pewności detekcji.
  - Podobieństwo ścieżki do profilu to cosinus między znormalizowaną średnią wektorów ścieżki a najbliższym zdjęciem profilu.
  - Progi: `≥ 0,45` → reporter (`is_reporter = True`, `enabled = False`); `0,30–0,45` → maska z `needs_review = True`; poniżej → osoba postronna.
  - Wektory ArcFace różnych osób na zdjęciu testowym miały podobieństwo najwyżej 0,21, a odbicie lustrzane tej samej osoby co najmniej 0,93, więc progi zostawiają duży margines na ≤ 1% fałszywych dopasowań.
  - Progi są w ustawieniach (`VELUM_REPORTER_ACCEPT`, `VELUM_REPORTER_REVIEW`).
- **Tekst w kadrze (WF-16).**
  - Maskowane są ramki słów należących do fragmentu z danymi osobowymi. W trybie ścisłym maskowane są wszystkie wykryte słowa.
  - Tablice są maskowane zawsze, gdy włączona jest kategoria `tekst`, niezależnie od OCR (rozdz. 1.4).
  - Ścieżki tekstu mają kategorię `tekst`, tablic `tablica`.
  - Dane osobowe w tekście: imiona i nazwiska, PESEL (z sumą kontrolną), numery dowodu i paszportu, telefony, e-maile, adresy, numery kont (NRB/IBAN z sumą kontrolną) i daty urodzenia. To suma list z WF-16 i WF-20, żeby M5 dostał gotowy moduł.
  - Język NER zależy od `JobConfig.language`; dla `auto` działają oba modele, a wynik to suma.
- **Profile reporterów (WF-42) w M4, bez próbki głosu.**
  - Pole `voice_enc` dochodzi w M5. Profil bez głosu nie nadaje się do zadania MP3 (WF-09): 422 „Profil reportera bez próbki głosu”.
  - Zdjęcia przychodzą jako JSON z base64, a wektory liczy proces API w pamięci. Multipart w Starlette zapisuje części większe niż 1 MiB do pliku tymczasowego, a WF-42 wymaga, żeby zdjęcia nie zostawały na dysku.
  - Każde zdjęcie musi zawierać dokładnie jedną twarz. W przeciwnym razie 422 ze wskazaniem numeru zdjęcia.
  - Limity: od 3 do 10 zdjęć, każde do 5 MB po zdekodowaniu, JPEG albo PNG.
  - Wektory są szyfrowane AES-256-GCM kluczem `keys.derive("reporter-profiles")` z AAD równym `id` profilu.
  - Usunięcie profilu kasuje wiersz. Zadanie, które w konfiguracji wskazuje usunięty profil, analizuje się bez niego, więc ta twarz jest maskowana.
- **Modele są pobierane przy budowie obrazu**, bo serwer jest on-premise bez internetu. Służy do tego polecenie `python -m velum_engine.models fetch <katalog>`, a katalog wskazuje `VELUM_MODELS_DIR`. Lokalnie modele leżą w `.models/` (w `.gitignore`).
- **GPU.** Detektory wybierają `CUDAExecutionProvider`, gdy `VELUM_DEVICE=cuda` i onnxruntime go oferuje; w przeciwnym razie CPU z ostrzeżeniem w logu. Obraz z `onnxruntime-gpu` nie jest częścią M4, bo zespół nie ma GPU do sprawdzenia.

## Ograniczenia globalne

- **Kategorie (WF-08, rozdz. 7.2):** kategoria wyłączona nie jest analizowana. Bez `twarze` detektor twarzy nie jest nawet ładowany; bez `tekst` nie są ładowane detektory tablic ani OCR. Dla MP3 analiza obrazu nie działa wcale (M3).
- **Twarze (WF-12):** każda klatka, także profil, częściowo zasłonięte i małe od 24 px wysokości w 1080p.
- **Śledzenie (WF-13):** maska na całej ścieżce, także w lukach do 1 s.
- **Reporter (WF-14, rozdz. 7.2):** dopasowanie poniżej progu → maska i `needs_review = true`. Reporterów może być kilku.
- **Maska (WF-17, z M3):** obszar +15%, wypełnienie albo pikselizacja; ramki w `Box` to wykryty obszar bez powiększenia, bo powiększenie robi render.
- **Ramki (`Box`)** w pikselach klatki w orientacji zapisu (tej samej, którą dekoduje render), przycięte do kadru, `w > 0` i `h > 0`, numer klatki w kolejności dekodowania.
- **Niezaszyfrowane dane tylko w pamięci** (rozdz. 7.2). Ani klatki, ani zdjęcia profilu, ani wycinki twarzy nie trafiają na dysk.
- **Każda operacja na profilach trafia do audytu** (WF-43), bez imienia i nazwiska reportera w `details`.
- **Licencje (NF-23):** każda nowa paczka i każdy model ma wpis w `docs/licencje.md`, z zaznaczeniem licencji niekomercyjnych (wytrenowane modele InsightFace).
- **Komunikaty po polsku.** Ruff (`check` i `format --check`) bez błędów. Małe commity w formacie Conventional Commits na gałęzi `feat/m4-wizja`. W łańcuchach poleceń zawsze `set -o pipefail`.

## Przegląd ryzyk

1. **Nagranie pionowe z telefonu (`rotation = 90` lub `270`).** Detektor dostaje obraz obrócony do pionu, a ramki wracają do układu zapisu, więc maska trafia w twarz w wyniku. Testy w Task 2 i 9.
2. **Obiekt widoczny tylko w jednej klatce albo z niską pewnością** (twarz mignęła w kadrze). ByteTrack go nie potwierdza, ale maska i tak powstaje. Testy w Task 3.
3. **Twarz reportera w złym świetle albo z boku, poniżej progu.** Zostaje zamaskowana i oznaczona do sprawdzenia, a nie odsłonięta. Dwie różne osoby nigdy nie są łączone przez rozpoznanie, bo dopasowanie liczymy per ścieżka. Testy w Task 5.
4. **Polskie znaki i rozbity OCR** (`Brzęczyszczykiewicz`, PESEL rozdzielony spacjami, „ul. Żółkiewska 12”). Wykrywanie danych łączy sąsiednie słowa linii, a numery dopasowuje po usunięciu spacji i myślników. Testy w Task 6.
5. **Profil reportera usunięty, gdy zadanie czeka w kolejce, albo zdjęcie z dwiema twarzami.** Analiza maskuje twarz zamiast się wywrócić, a API odrzuca zdjęcie z komunikatem. Testy w Task 10 i 11.

---

### Task 1: zależności, ustawienia wizji, modele i rozszerzenie kontraktu

**Pliki:**
- Zmień: `engine/pyproject.toml`, `pyproject.toml` (znacznik `models`), `.gitignore` (`.models/`), `engine/velum_engine/contract.py`, `engine/tests/test_contract.py`
- Utwórz: `engine/velum_engine/vision/__init__.py`, `engine/velum_engine/vision/settings.py`, `engine/velum_engine/models.py`, `engine/tests/conftest.py`, `engine/tests/test_models_fetch.py`, `docs/licencje.md`

**Interfejsy:**
- Produkuje w `velum_engine.contract`:
  - `@dataclass(frozen=True, eq=False) ReporterProfile(id: int, face: np.ndarray, voice: np.ndarray | None = None)`; `face` ma kształt `(n, 512)`, `float32`, wiersze znormalizowane;
  - nowe pole `JobConfig.reporters: tuple[ReporterProfile, ...] = ()`; istniejące pola i ich kolejność bez zmian.
- Produkuje `velum_engine.vision.settings`:
  - `@dataclass(frozen=True) VisionSettings`:
    - `models_dir: Path`, `device: str = "cpu"`, `stride: int = 1`;
    - `face_det_size: int = 1280`, `face_threshold: float = 0.5`;
    - `plate_threshold: float = 0.25`, `text_threshold: float = 0.5`;
    - `reporter_accept: float = 0.45`, `reporter_review: float = 0.30`, `reporter_samples: int = 10`.
  - `providers(device: str) -> list[str]`: `["CUDAExecutionProvider", "CPUExecutionProvider"]`, gdy `device == "cuda"` i onnxruntime oferuje CUDA; w przeciwnym razie `["CPUExecutionProvider"]`, a przy `cuda` dodatkowo ostrzeżenie w logu.
- Produkuje `velum_engine.models`:
  - `fetch(models_dir: Path) -> None` pobiera `buffalo_l` do `models_dir/insightface/models/buffalo_l` i model tablic do `models_dir/open-image-models`; drugi raz nic nie pobiera;
  - `missing(models_dir: Path) -> list[str]` zwraca brakujące pliki modeli;
  - `python -m velum_engine.models fetch <katalog>` (argparse).
- Produkuje `engine/tests/conftest.py`:
  - fixture `models_dir`: `Path(os.environ.get("VELUM_MODELS_DIR", "<repo>/.models"))`; testy ze znacznikiem `models` są pomijane z komunikatem „brak modeli: uruchom python -m velum_engine.models fetch .models”, gdy `missing()` nie jest puste.

- [ ] **Krok 1:** testy:
  - `test_job_config_reporters_default_empty`: `JobConfig(...)` bez `reporters` ma `()`;
  - `test_vision_settings_defaults`: wartości domyślne jak wyżej;
  - `test_providers_fall_back_to_cpu`: `providers("cuda")` na maszynie bez CUDA → `["CPUExecutionProvider"]`;
  - `test_missing_lists_absent_models(tmp_path)`: pusty katalog → niepusta lista;
  - `test_fetch_is_idempotent` (`@pytest.mark.models`): `fetch(models_dir)` drugi raz nie zmienia `mtime` plików.
- [ ] **Krok 2:** `uv run pytest engine/tests -q` → FAIL.
- [ ] **Krok 3:** zależności silnika:
  - `onnxruntime>=1.20`, `insightface>=2.1`, `open-image-models>=0.6`, `rapidocr>=3.10`, `trackers>=2.7`, `opencv-python-headless>=4.10`, `spacy>=3.8,<3.9`;
  - modele spaCy jako zależności z URL (`pl_core_news_sm-3.8.0`, `en_core_web_sm-3.8.0`, wheel z `github.com/explosion/spacy-models/releases`);
  - `uv lock`, `uv sync`.
  
  Gdy biblioteka pozwala tylko na katalog w `HOME` (open-image-models: `Path.home() / ".cache"`), `fetch` i detektor podają ścieżkę jawnie, jeśli API na to pozwala; w przeciwnym razie ruling i `HOME` ustawione w obrazie (Task 12). Znacznik `models` w `[tool.pytest.ini_options] markers`.
- [ ] **Krok 4:** `docs/licencje.md` (NF-23): tabela „paczka / model — licencja — użycie komercyjne” dla wszystkich zależności z Task 1 i modeli: `buffalo_l` (InsightFace, wytrenowane modele tylko do badań niekomercyjnych — do wymiany przy wdrożeniu komercyjnym), YOLOv9 tablic (open-image-models, MIT), PP-OCRv6 (Apache-2.0), spaCy pl/en (licencje modeli z ich kart: `pl_core_news_sm` GPL-3.0, `en_core_web_sm` MIT) oraz zależności z M0–M3.
- [ ] **Krok 5:** `uv run python -m velum_engine.models fetch .models`, potem `uv run pytest engine/tests -q` → PASS (z testem `models`).
- [ ] **Krok 6:** commity: `build(engine): dodaj biblioteki detekcji, OCR, śledzenia i NER`, `feat(engine): dodaj ustawienia analizy obrazu i pobieranie modeli`, `feat(engine): przekazuj profile reporterów w konfiguracji zadania`, `docs: dodaj listę licencji bibliotek i modeli`.

### Task 2: orientacja klatki i ramki

**Pliki:**
- Utwórz: `engine/velum_engine/vision/geometry.py`, `engine/tests/test_vision_geometry.py`

**Interfejsy:**
- Produkuje `velum_engine.vision.geometry`:
  - `@dataclass(frozen=True) Detection(x0: float, y0: float, x1: float, y1: float, score: float, payload: Any = None)` — ramka w układzie klatki, którą dostał detektor; `payload` to dane specyficzne dla detektora (np. wektor twarzy);
  - `upright(rgb: np.ndarray, rotation: int) -> np.ndarray`: klatka tak, jak ją wyświetla odtwarzacz;
  - `to_stored(det: Detection, rotation: int, width: int, height: int) -> Detection`: ramka z obrazu `upright` przeliczona na układ zapisu (`width`, `height` to wymiary w zapisie);
  - `to_box(det: Detection, frame: int, width: int, height: int) -> Box | None`: zaokrąglenie na zewnątrz, przycięcie do kadru, `None` dla pustej ramki.

  Konwencję znaku `rotation` ustal empirycznie: `make_media(rotation=r)` i `probe` z M3 dają `MediaInfo.rotation`, a orientację wyświetlaną wyznacza `av.open` z filtrem `transpose` albo `ffmpeg` z autorotacją (test pomijany, gdy brak `ffmpeg` w `PATH`). Wynik zapisz w docstringu `upright`.

- [ ] **Krok 1:** testy:
  - `test_upright_matches_player_orientation` (parametryzowany po 0/90/180/270): klatka z asymetrycznym znacznikiem w lewym górnym rogu zapisu; po `upright` znacznik jest tam, gdzie pokazuje go odtwarzacz;
  - `test_to_stored_roundtrip` (po 4 obrotach): wycinek `upright(img)` w ramce `d` jest równy (z dokładnością do obrotu) wycinkowi `img` w ramce `to_stored(d, …)`;
  - `test_to_box_clips_to_frame`: ramka wychodząca poza kadr → przycięta; całkiem poza kadrem → `None`;
  - `test_to_box_rounds_outward`: `Detection(10.6, 20.4, 30.2, 40.9)` → `Box(x=10, y=20, w=21, h=21)`.
- [ ] **Krok 2:** → FAIL.
- [ ] **Krok 3:** implementacja (`np.rot90`, przeliczenie narożników).
- [ ] **Krok 4:** → PASS.
- [ ] **Krok 5:** commit: `feat(vision): obracaj klatki do pionu i przeliczaj ramki na układ zapisu`.

### Task 3: śledzenie obiektów (ByteTrack) z wypełnianiem luk

**Pliki:**
- Utwórz: `engine/velum_engine/vision/tracking.py`, `engine/tests/test_vision_tracking.py`

**Interfejsy:**
- Konsumuje: `Detection`, `to_box` (Task 2).
- Produkuje `velum_engine.vision.tracking`:
  - `@dataclass TrackedObject(boxes: list[Box], scores: list[float], samples: list[Any])`; `samples` to `payload` z najwyżej `keep_samples` detekcji o najwyższej pewności;
  - `class ObjectTracker`:
    - `__init__(self, fps: float, width: int, height: int, *, threshold: float, stride: int = 1, keep_samples: int = 0)`;
    - `update(self, frame: int, detections: list[Detection]) -> None`, ramki w układzie zapisu;
    - `finish(self, frame_count: int) -> list[TrackedObject]`.
  - Konfiguracja `ByteTrackTracker`:
    - `lost_track_buffer = ceil(fps / stride)`, czyli 1 s (WF-13);
    - `frame_rate = fps / stride`;
    - `track_activation_threshold = high_conf_det_threshold = threshold`;
    - `minimum_consecutive_frames = 1`.
  - Zachowanie `finish`:
    1. Detekcje bez potwierdzonej ścieżki (`tracker_id == −1`) albo niezwrócone przez tracker stają się osobnymi `TrackedObject` z jedną ramką.
    2. Luki wewnątrz ścieżki są wypełniane interpolacją liniową ramek; luka nie przekracza 1 s, bo dłuższą ByteTrack rozcina.
    3. Przy `stride > 1` każda ścieżka jest przedłużona o `stride − 1` klatek w obie strony (kopią skrajnej ramki), w granicach `[0, frame_count)`.
    4. Ramka zwracana przez ścieżkę to ramka detekcji, a nie wygładzona przez filtr Kalmana, bo maska ma zakryć to, co wykrył detektor.

- [ ] **Krok 1:** testy (`fps=25`):
  - `test_occlusion_half_second_keeps_mask` (T-06): obiekt wykryty w klatkach 0–20 i 33–60, przesuwa się o 2 px na klatkę → jedna ścieżka z ramkami we wszystkich klatkach 0–60, a klatka 27 leży między ramkami 20 i 33;
  - `test_gap_over_one_second_splits_track`: luka 40 klatek → dwie ścieżki, brak ramek w luce;
  - `test_unconfirmed_detection_is_kept`: obiekt tylko w jednej klatce → ścieżka z jedną ramką;
  - `test_low_confidence_detection_is_kept`: detekcja z `score == threshold` w każdej klatce → każda klatka ma ramkę;
  - `test_stride_pads_track_ends`: `stride=5`, obiekt w próbkach 10, 15, 20 → ramki 6–24;
  - `test_two_objects_stay_separate`: dwa obiekty mijające się bez nakładania → dwie ścieżki;
  - `test_samples_keep_best_scores`: `keep_samples=2` → `payload` dwóch detekcji o najwyższym `score`.
- [ ] **Krok 2:** → FAIL.
- [ ] **Krok 3:** implementacja.
- [ ] **Krok 4:** → PASS.
- [ ] **Krok 5:** commity: `feat(vision): śledź obiekty ByteTrackiem i wypełniaj luki do 1 s`, `feat(vision): maskuj także detekcje niepotwierdzone przez tracker`.

### Task 4: detektory twarzy, tablic i tekstu

**Pliki:**
- Utwórz: `engine/velum_engine/vision/faces.py`, `engine/velum_engine/vision/plates.py`, `engine/velum_engine/vision/text.py`, `engine/tests/test_vision_detectors.py`, `engine/tests/assets.py` (generatory obrazów testowych)

**Interfejsy:**
- Konsumuje: `VisionSettings`, `providers`, `Detection`.
- Produkuje:
  - `faces.FaceDetector(settings: VisionSettings, *, embeddings: bool)`:
    - `detect(bgr: np.ndarray) -> list[Detection]`;
    - przy `embeddings=True` `payload` to `normed_embedding` (`float32`, 512), a przy `False` moduł rozpoznawania nie jest ładowany (`allowed_modules=["detection"]`);
    - `det_size = (face_det_size, face_det_size)`, `det_thresh = face_threshold`, `root = models_dir / "insightface"`.
  - `faces.embed_photo(settings: VisionSettings, image: bytes) -> np.ndarray`:
    - dekoduje JPEG/PNG w pamięci (`cv2.imdecode`), ustawia według EXIF `Orientation`;
    - wymaga dokładnie jednej twarzy, inaczej `ValueError("Na zdjęciu musi być dokładnie jedna twarz")`;
    - zwraca wektor 512.
  - `plates.PlateDetector(settings: VisionSettings)` z `detect(bgr) -> list[Detection]`: model `yolo-v9-s-608-license-plate-end2end` przez `create_detector`, próg `plate_threshold`.
  - `text.TextDetector(settings: VisionSettings)` z `detect(bgr) -> list[TextLine]`:
    - `@dataclass TextLine(words: list[Detection])`, gdzie `payload` każdego słowa to jego tekst;
    - `RapidOCR` z `return_word_box=True`, słowa poniżej `text_threshold` są pominięte.
  - Detektory ładują modele leniwie przy pierwszym `detect` i są bezpieczne do ponownego użycia między zadaniami w jednym procesie.
- Produkuje `engine/tests/assets.py`:
  - `group_photo() -> np.ndarray`: `insightface.data.get_image("t1")` (6 twarzy, BGR);
  - `plate_scene() -> np.ndarray`: syntetyczna polska tablica „KR 1234A” na tle (1920×1080), jak w rozpoznaniu przed planem;
  - `text_scene(lines: list[str]) -> np.ndarray`: tekst czcionką z polskimi znakami (`DejaVuSans` z pakietu `matplotlib` albo czcionka dołączona do `cv2`/`PIL`; bez zależności od systemu).

- [ ] **Krok 1:** testy, wszystkie `@pytest.mark.models`:
  - `test_faces_found_on_group_photo`: 6 twarzy, każda `score ≥ 0.5`;
  - `test_small_face_found_in_1080p` (WF-12): twarz z `group_photo` zmniejszona do 24 px wysokości i wklejona w szarą klatkę 1920×1080 → co najmniej jedna detekcja, której ramka pokrywa wklejoną twarz w IoU ≥ 0,3;
  - `test_face_embeddings_only_when_requested`: `embeddings=False` → `payload is None`;
  - `test_embed_photo_requires_single_face`: `group_photo` → `ValueError`; wycinek z jedną twarzą → wektor o normie 1;
  - `test_plate_found` (T-08, test dymny): `plate_scene()` → co najmniej jedna ramka z IoU ≥ 0,5 względem narysowanej tablicy;
  - `test_text_words_with_polish_letters`: `text_scene(["Grzegorz Brzęczyszczykiewicz"])` → słowa `["Grzegorz", "Brzęczyszczykiewicz"]` z osobnymi ramkami.
- [ ] **Krok 2:** → FAIL.
- [ ] **Krok 3:** implementacja.
- [ ] **Krok 4:** → PASS.
- [ ] **Krok 5:** commity: `feat(vision): wykrywaj twarze SCRFD i licz wektory ArcFace`, `feat(vision): wykrywaj tablice rejestracyjne`, `feat(vision): odczytuj tekst w kadrze z ramkami słów`.

### Task 5: rozpoznanie reportera

**Pliki:**
- Utwórz: `engine/velum_engine/vision/reporters.py`, `engine/tests/test_vision_reporters.py`

**Interfejsy:**
- Konsumuje: `ReporterProfile`, `VisionSettings`.
- Produkuje `velum_engine.vision.reporters`:
  - `@dataclass(frozen=True) Match(similarity: float, is_reporter: bool, needs_review: bool)`;
  - `match(samples: list[np.ndarray], profiles: Sequence[ReporterProfile], *, accept: float, review: float) -> Match`:
    - brak profili albo próbek → `Match(0.0, False, False)`;
    - `centroid = normalize(mean(samples))`, `similarity = max(profile.face @ centroid)` po wszystkich profilach;
    - `similarity ≥ accept` → reporter; `review ≤ similarity < accept` → `needs_review`; poniżej → nikt.

- [ ] **Krok 1:** testy (wektory syntetyczne, bez modeli):
  - `test_reporter_matched_above_accept`;
  - `test_uncertain_match_needs_review` (rozdz. 7.2): podobieństwo 0,40 → `is_reporter=False`, `needs_review=True`;
  - `test_stranger_not_flagged`: 0,10 → oba `False`;
  - `test_any_of_several_reporters_matches`: dwa profile, ścieżka pasuje do drugiego;
  - `test_no_profiles_means_no_reporter`;
  - `test_group_photo_identities` (`@pytest.mark.models`, T-05 na zdjęciach): profil z 3 wariantów twarzy nr 0 z `group_photo` (odbicie lustrzane, jasność ×0,7, przeskalowanie ×0,6) → twarz nr 0 jest reporterem, pozostałe 5 nie są i nie mają `needs_review`.
- [ ] **Krok 2:** → FAIL.
- [ ] **Krok 3:** implementacja.
- [ ] **Krok 4:** → PASS.
- [ ] **Krok 5:** commit: `feat(vision): rozpoznawaj reportera po wektorach twarzy`.

### Task 6: wykrywanie danych osobowych w tekście

**Pliki:**
- Utwórz: `engine/velum_engine/pii.py`, `engine/tests/test_pii.py`

**Interfejsy:**
- Konsumuje: `Language`.
- Produkuje `velum_engine.pii`:
  - `class PiiType(StrEnum)`: `imie_nazwisko`, `pesel`, `dokument`, `telefon`, `email`, `adres`, `konto`, `data_urodzenia`;
  - `@dataclass(frozen=True) Span(start: int, end: int, type: PiiType)`, indeksy słów, `end` wyłączny;
  - `find_pii(words: Sequence[str], language: Language) -> list[Span]`, spany bez nakładania (przy kolizji wygrywa dłuższy);
  - reguły:
    - działają na sklejonych sąsiednich słowach, więc numer rozbity spacjami albo myślnikami też pasuje;
    - **PESEL:** 11 cyfr z poprawną sumą kontrolną;
    - **telefon:** 9 cyfr albo `+48` i 9 cyfr;
    - **e-mail:** standardowa postać adresu;
    - **dowód osobisty:** 3 litery i 6 cyfr z sumą kontrolną;
    - **paszport:** 2 litery i 7 cyfr;
    - **konto:** NRB (26 cyfr) albo IBAN `PL` z poprawną sumą mod 97;
    - **adres:** `ul.`/`al.`/`pl.`/`os.` i słowa do numeru domu włącznie, albo kod pocztowy `NN-NNN` z następnym słowem;
    - **data urodzenia:** data `DD.MM.RRRR` albo `DD-MM-RRRR` poprzedzona „ur.”/„urodzony”/„urodzona”/„born”;
  - NER:
    - `persName` z `pl_core_news_sm` albo `PERSON` z `en_core_web_sm` daje `imie_nazwisko`;
    - modele ładowane leniwie i raz na proces;
    - `Language.AUTO` uruchamia oba modele.

- [ ] **Krok 1:** testy:
  - `test_pesel_with_valid_checksum`: `["PESEL", "44051401359"]` → `Span(1, 2, pesel)`; `44051401358` → brak;
  - `test_pesel_split_by_spaces`: `["440514", "01359"]` → jeden span;
  - `test_phone_numbers`: `["tel", "601", "234", "567"]`, `["+48", "601234567"]`;
  - `test_email`, `test_id_card_checksum` (`ABA300000` poprawny), `test_iban_checksum`;
  - `test_street_address`: `["ul.", "Żółkiewska", "12"]` → jeden span `adres`;
  - `test_birth_date`: `["ur.", "14.05.1944"]`;
  - `test_person_name_pl`: `["Grzegorz", "Brzęczyszczykiewicz"]`, język `pl` → `imie_nazwisko`;
  - `test_person_name_en`: `["Anna", "Nowak"]`, język `en`;
  - `test_plain_text_has_no_pii`: `["Apteka", "Zdrowie", "czynne", "8-20"]`, język `pl` → brak.
- [ ] **Krok 2:** → FAIL.
- [ ] **Krok 3:** implementacja.
- [ ] **Krok 4:** → PASS.
- [ ] **Krok 5:** commity: `feat(engine): wykrywaj numery i adresy z danymi osobowymi`, `feat(engine): rozpoznawaj imiona i nazwiska modelami spaCy`.

### Task 7: analizator obrazu

**Pliki:**
- Utwórz: `engine/velum_engine/vision/analyzer.py`, `engine/tests/test_vision_analyzer.py`

**Interfejsy:**
- Konsumuje: wszystko z Task 2–6.
- Produkuje `velum_engine.vision.analyzer.VisionAnalyzer` (implementuje `VideoAnalyzer`):
  - `__init__(self, settings: VisionSettings, *, faces: Callable[[bool], Detector] | None = None, plates: Callable[[], Detector] | None = None, text: Callable[[], TextReader] | None = None)`, gdzie `Detector`/`TextReader` to protokoły z metodą `detect`; domyślnie prawdziwe detektory z Task 4 tworzone raz na instancję;
  - `begin(info, config)`:
    - tworzy trackery dla włączonych kategorii (`twarze` → twarze; `tekst` → tablice i tekst);
    - wektory twarzy tylko wtedy, gdy `config.reporters` nie jest puste;
  - `process(index, rgb)`:
    - analizuje klatki z `index % stride == 0`;
    - obraca `upright` i konwertuje RGB → BGR;
    - wywołuje detektory włączonych kategorii, przelicza ramki `to_stored` i przekazuje je trackerom;
    - dla tekstu: `find_pii` na słowach linii (albo wszystkie słowa w trybie ścisłym) i do trackera tekstu trafiają ramki słów ze spanów;
  - `finish() -> list[Track]`:
    - twarze: `TrackCategory.TWARZ`, `confidence = max(scores)`, `match` z `config.reporters`; reporter ma `is_reporter=True` i `enabled=False`, niepewny `needs_review=True`;
    - tablice: `TrackCategory.TABLICA`, zawsze `enabled=True`;
    - tekst: `TrackCategory.TEKST`;
    - `source = TrackSource.AUTO`.

- [ ] **Krok 1:** testy na atrapach detektorów (bez modeli):
  - `test_disabled_category_not_analyzed` (rozdz. 7.2): tylko `tekst` → atrapa twarzy nie została utworzona ani wywołana; tylko `twarze` → atrapy tablic i OCR nie zostały utworzone;
  - `test_plates_masked_whenever_text_enabled` (rozdz. 1.4): kategoria `tekst`, OCR bez danych osobowych → ścieżka `tablica`, brak ścieżek `tekst`;
  - `test_only_pii_words_masked`: OCR zwraca linię `["Apteka", "Jan", "Kowalski"]` → ramki tylko słów 2 i 3;
  - `test_strict_mode_masks_all_text` (WF-16): ta sama linia z `text_strict_mode=True` → wszystkie 3 słowa;
  - `test_reporter_track_left_unmasked` (WF-14): atrapa twarzy z wektorem równym wektorowi profilu → `is_reporter=True`, `enabled=False`;
  - `test_uncertain_reporter_masked_for_review`: podobieństwo 0,40 → `enabled=True`, `needs_review=True`;
  - `test_rotated_frame_boxes_in_stored_coordinates`: `rotation=90`, atrapa zwraca ramkę w układzie pionowym → `Box` w układzie zapisu (zgodnie z Task 2);
  - `test_stride_skips_frames`: `stride=3`, 9 klatek → atrapa wywołana 3 razy, ścieżka obejmuje klatki 0–8;
  - `test_analysis_through_pipeline`: `pipeline.analyze` z materiałem z `make_media` i `VisionAnalyzer` na atrapach → ścieżki w wyniku, a `progress` rośnie z klatkami.
- [ ] **Krok 2:** → FAIL.
- [ ] **Krok 3:** implementacja.
- [ ] **Krok 4:** → PASS.
- [ ] **Krok 5:** commity: `feat(vision): dodaj analizator obrazu łączący detektory i śledzenie`, `feat(vision): pomijaj reportera i oznaczaj niepewne dopasowania`.

### Task 8: profile reporterów — model, szyfrowanie, migracja

**Pliki:**
- Utwórz: `backend/app/models/reporter.py`, `backend/app/reporters.py`, `backend/migrations/versions/0005_reporter_profiles.py`, `backend/tests/test_reporters_service.py`
- Zmień: `backend/app/models/__init__.py`, `backend/app/audit.py`, `backend/tests/test_models_jobs.py` (nazwy ograniczeń nowych tabel)

**Interfejsy:**
- Produkuje model `ReporterProfile` (tabela `reporter_profiles`):
  - `id: int` (PK), `name: str` (1–128 znaków), `photo_count: int` (≥ 3);
  - `face_enc: bytes`, `voice_enc: bytes | None` (M5);
  - `created_at`, `created_by` (FK `users.id`, `ON DELETE SET NULL`).
- Produkuje `app.reporters`:
  - `create(db, keys: KeyProvider, *, name: str, embeddings: np.ndarray, created_by: User) -> ReporterProfile`: `flush` dla `id`, potem szyfrowanie `face_enc`;
  - `load(db, keys, ids: Sequence[int]) -> tuple[ReporterProfile_contract, ...]`: pomija nieistniejące `id` z ostrzeżeniem w logu;
  - `delete(db, profile_id: int) -> bool`;
  - szyfrowanie:
    - AES-256-GCM kluczem `keys.derive("reporter-profiles")`;
    - format `b"\x01" + nonce(12) + szyfrogram`;
    - AAD = `profile.id.to_bytes(8, "big")`;
    - treść to `np.float32` w kolejności C, kształt `(n, 512)`.
- Produkuje akcje audytu `REPORTER_CREATED = "reporter.created"`, `REPORTER_DELETED = "reporter.deleted"`.

- [ ] **Krok 1:** testy:
  - `test_profile_roundtrip`: `create` → `load` zwraca te same wektory;
  - `test_embeddings_not_stored_in_plaintext`: bajty wektora nie występują w `face_enc`;
  - `test_ciphertext_bound_to_profile`: `face_enc` przeniesiony do innego profilu → `load` rzuca `InvalidTag`;
  - `test_load_skips_deleted_profiles`: `load([1, 999])` → jeden profil;
  - `test_migration_matches_models` (rozszerzenie istniejącego testu nazw ograniczeń).
- [ ] **Krok 2:** → FAIL.
- [ ] **Krok 3:** implementacja i migracja `0005` (`down_revision = "0004"`, czyli `stage_attempt` z M3; nazwy ograniczeń przez `op.f(...)`).
- [ ] **Krok 4:** → PASS.
- [ ] **Krok 5:** commity: `feat(reporters): dodaj model profilu reportera i migrację`, `feat(reporters): szyfruj wektory cech profilu kluczem z klucza głównego`.

### Task 9: API profili reporterów

**Pliki:**
- Utwórz: `backend/app/api/reporters.py`, `backend/tests/test_reporters_api.py`
- Zmień: `backend/app/main.py`, `backend/app/config.py`

**Interfejsy:**
- Konsumuje: `app.reporters`, `faces.embed_photo`.
- Produkuje `Settings`:
  - `models_dir: Path = Path("/opt/velum/models")`, `device: str = "cpu"`, `vision_stride: int = 1`;
  - `reporter_accept: float = 0.45`, `reporter_review: float = 0.30`;
  - `vision_settings() -> VisionSettings`.
- Produkuje dependency `get_photo_embedder() -> Callable[[bytes], np.ndarray]`, domyślnie `embed_photo` z ustawieniami; testy go podmieniają.
- Produkuje endpointy `/api/reporters`:
  - `POST` (tylko `admin`):
    - body `{"name": str, "photos": [base64, ...]}`, 3–10 zdjęć, każde ≤ 5 MB po dekodowaniu;
    - 201 `{"id", "name", "photo_count", "has_voice": false, "created_at"}`;
    - zdjęcie bez twarzy albo z kilkoma twarzami → 422 `"Zdjęcie {n}: na zdjęciu musi być dokładnie jedna twarz"`;
    - mniej niż 3 zdjęcia → 422 `"Profil wymaga co najmniej 3 zdjęć twarzy"`;
    - audyt `reporter.created` z `details={"photos": n}`;
    - obliczenia w puli wątków (`run_in_threadpool`);
  - `GET` (`admin`, `redaktor`, `operator`): lista `{"id", "name", "has_voice"}` — operator wybiera profile w konfiguracji zadania (WF-09);
  - `DELETE /{id}` (tylko `admin`): 204, audyt `reporter.deleted`; nieistniejący → 404 `"Nie ma takiego profilu"`.

- [ ] **Krok 1:** testy (podmieniony embedder: deterministyczny wektor z hasha bajtów; specjalne bajty `b"dwie-twarze"` → `ValueError`):
  - `test_admin_creates_profile` (WF-42): 201, wiersz z `photo_count == 3`, audyt;
  - `test_two_photos_rejected`: 422 i brak wiersza;
  - `test_photo_with_two_faces_rejected`: 422 z numerem zdjęcia;
  - `test_oversized_photo_rejected`: 5 MB + 1 B → 422;
  - `test_non_admin_cannot_create_or_delete`: operator i redaktor → 403;
  - `test_operator_lists_profiles`: lista bez wektorów;
  - `test_delete_profile`: 204, wiersz usunięty, audyt;
  - `test_photos_not_written_to_disk` (WF-42): katalog danych (`data_dir`) i `tempfile.gettempdir()` mają po żądaniu te same pliki co przed nim.
- [ ] **Krok 2:** → FAIL.
- [ ] **Krok 3:** implementacja.
- [ ] **Krok 4:** → PASS.
- [ ] **Krok 5:** commity: `feat(api): dodaj zakładanie i usuwanie profili reporterów`, `feat(api): udostępnij listę profili reporterów do konfiguracji zadania`.

### Task 10: profile w zadaniach i detektory w workerze

**Pliki:**
- Zmień: `backend/app/api/jobs.py`, `backend/app/processing.py`, `backend/tests/test_jobs_api.py`, `backend/tests/test_processing.py`

**Interfejsy:**
- Konsumuje: `app.reporters.load`, `VisionAnalyzer`, `Settings.vision_settings`.
- Zmienia `POST /api/jobs`:
  - każdy `reporter_id` musi istnieć, w przeciwnym razie 422 `UNKNOWN_REPORTER` (`"Nieznany profil reportera"`);
  - dla pliku MP3 profil bez `voice_enc` daje błąd w wyniku tego pliku: `"Profil reportera bez próbki głosu"` (WF-09); pozostałe pliki partii przechodzą.
- Zmienia `app.processing`:
  - `default_analyzers()` zwraca `(VisionAnalyzer(settings.vision_settings()), NullAudioAnalyzer())`; jedna instancja `VisionAnalyzer` na proces workera (modele ładowane raz), tworzona leniwie;
  - `run_analysis` przekazuje `dataclasses.replace(job.config(), reporters=reporters.load(db, keys, job.reporter_ids))`.

- [ ] **Krok 1:** testy:
  - `test_job_with_existing_reporter_accepted`, `test_job_with_unknown_reporter_rejected`;
  - `test_mp3_requires_voice_sample` (WF-09, T-23 częściowo): partia MP4 + MP3 z profilem bez głosu → MP4 przyjęty, MP3 z komunikatem;
  - `test_analysis_receives_reporter_profiles`: atrapa analizatora zapisuje `config.reporters` → wektory profilu;
  - `test_deleted_reporter_ignored_in_analysis`: profil usunięty po utworzeniu zadania → analiza kończy się `do_przegladu`, `config.reporters == ()`.
- [ ] **Krok 2:** → FAIL.
- [ ] **Krok 3:** implementacja.
- [ ] **Krok 4:** → PASS (cały zestaw).
- [ ] **Krok 5:** commity: `feat(jobs): sprawdzaj profile reporterów w konfiguracji zadania`, `feat(processing): analizuj obraz detektorami z profilami reporterów`.

### Task 11: test całościowy na prawdziwych modelach

**Pliki:**
- Utwórz: `engine/tests/test_vision_end_to_end.py`

**Interfejsy:**
- Konsumuje: `make_media` (z `pattern`), `pipeline.analyze`, `pipeline.render`, `VisionAnalyzer`, `assets`.

- [ ] **Krok 1:** testy `@pytest.mark.models`, materiał 1280×720, 25 klatek/s:
  - **Klatki:** `group_photo` przeskalowane do kadru, przesunięte o 2 px na klatkę, 50 klatek.
  - **Zasłonięcie:** w klatkach 20–31 (0,5 s) twarz nr 1 jest zasłonięta szarym prostokątem („słup”).
  - **Profil:** z 3 wariantów twarzy nr 0, jak w Task 5.
  - `test_reporter_unmasked_others_masked` (T-05):
    - po `analyze` i `render` piksele twarzy nr 0 w wyniku różnią się od oryginału najwyżej o szum kodeka (średnia różnica Y < 6);
    - pozostałe 5 twarzy w każdej klatce ma wypełnienie (Y ≈ 16 ± 3 w środku twarzy).
  - `test_occluded_face_mask_continuous` (T-06): twarz nr 1 ma ramkę w każdej klatce 0–49, w tym 20–31, i w klatce 32 (wyjście zza słupa) jest zamaskowana.
  - `test_rotated_phone_video_masked` (ryzyko 1): ten sam materiał zapisany z `rotation=90` → w wyniku, po zastosowaniu obrotu, twarze innych osób są zamaskowane.
  - `test_text_and_plate_masked`: klatki z `text_scene(["PESEL 44051401359"])` i `plate_scene()` → słowo z PESEL i tablica zamaskowane, słowo „PESEL” nie.
- [ ] **Krok 2:** → FAIL (przed Task 7 i 10 nie ma analizatora; jeśli wszystko już jest, test ma od razu przejść — sprawdź, że wyłączenie maskowania w `finish` daje FAIL, i przywróć).
- [ ] **Krok 3:** poprawki, jeśli potrzebne.
- [ ] **Krok 4:** → PASS; zanotuj czas testu na CPU.
- [ ] **Krok 5:** commit: `test(vision): sprawdź reportera, zasłonięcie i obrót na prawdziwych modelach`.

### Task 12: wdrożenie i weryfikacja na działającym stosie

**Pliki:**
- Zmień: `deploy/backend.Dockerfile`, `docker-compose.yml`, `docker-compose.gpu.yml`, `README.md`

**Interfejsy:**
- Obraz:
  - pakiety systemowe `libgl1` i `libglib2.0-0` (OpenCV);
  - warstwa `RUN python -m velum_engine.models fetch /opt/velum/models` przed kopiowaniem kodu backendu, żeby zmiana kodu nie pobierała modeli ponownie;
  - `ENV VELUM_MODELS_DIR=/opt/velum/models`;
  - modele są czytelne dla użytkownika `velum`.
- `docker-compose.yml` przekazuje `VELUM_VISION_STRIDE` (domyślnie 1) do `backend` i `worker`.

- [ ] **Krok 1:** budowa obrazu i `docker compose up -d`.
- [ ] **Krok 2:** e2e skryptem w scratchpadzie (jak w M3), z `VELUM_VISION_STRIDE=5`, żeby test na CPU trwał minuty:
  - założenie profilu z 3 zdjęć (twarz nr 0 z `group_photo`) przez API: 201;
  - materiał z Task 11 (MP4 1280×720, 2 s) wgrany przez API z `reporter_ids=[id]`;
  - analiza kończy się `do_przegladu`, a postęp rośnie w trakcie;
  - zatwierdzenie, render i pobranie wyniku: reporter odsłonięty, pozostałe twarze zamaskowane (porównanie jak w Task 11);
  - nagranie pionowe (`rotation=90`) daje maski na twarzach;
  - w wolumenie danych, katalogu tymczasowym i warstwach kontenera nie ma plików ze zdjęciami profilu (wyszukiwanie fragmentu bajtów zdjęcia jak w M3);
  - zadanie MP3 z profilem bez głosu odrzucone komunikatem.
- [ ] **Krok 3:** README: sekcje „Modele i licencje” (pobieranie, `VELUM_MODELS_DIR`, odnośnik do `docs/licencje.md`) i „Profile reporterów” (przykład `curl`); opis `VELUM_VISION_STRIDE` i `VELUM_DEVICE`.
- [ ] **Krok 4:** stos z powrotem z `VELUM_VISION_STRIDE=1`.
- [ ] **Krok 5:** commity: `build(deploy): wbuduj modele w obraz workera`, `docs: opisz modele, profile reporterów i ustawienia analizy`.
