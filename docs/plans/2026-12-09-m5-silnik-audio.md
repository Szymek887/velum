# M5: silnik audio — plan implementacji

> **Dla agentów:** wymagany sub-skill: superpowers:subagent-driven-development (zalecany) lub superpowers:executing-plans. Kroki używają checkboxów (`- [ ]`) do śledzenia postępu.

**Cel:** analiza mowy dzieli nagranie na mówców, tworzy transkrypcję PL/EN z czasami słów i językiem każdego segmentu, rozpoznaje reportera (po twarzy widocznej podczas wypowiedzi albo po próbce głosu) i oznacza w transkrypcji dane osobowe. Render zastępuje wycięte słowa bipem albo ciszą, zmienia głos wszystkich mówców poza reporterem konwersją głosu i zapisuje dźwięk w tym samym kodeku co wejście. Eksport zawiera napisy i transkrypcję ze znacznikami `[usunięto]`. Administrator dodaje do profilu reportera próbkę głosu, z której zostaje tylko zaszyfrowany wektor cech.

**Architektura:**
- **Pakiet `velum_engine.audio`** implementuje protokół `AudioAnalyzer` z M3. Każdy model jest osobną klasą (`Diarizer`, `Transcriber`, `VoiceEmbedder`, `VoiceConverter`), a `SpeechAnalyzer` dostaje ich fabryki, więc testy logiki działają na atrapach, a testy z prawdziwymi modelami mają znacznik `models` (jak w M4).
- **Gotowe modele (zasada projektu, rozdz. 14):**
  - transkrypcja: faster-whisper (CTranslate2), model `large-v3-turbo`, `int8` na CPU; w testach `tiny`;
  - diaryzacja: `sherpa-onnx` (`OfflineSpeakerDiarization`) z modelem segmentacji pyannote 3.0 w ONNX i wektorami mówców WeSpeaker ResNet34 (VoxCeleb) do grupowania; modele z wydań sherpa-onnx na GitHubie, bez konta i tokenu Hugging Face;
  - wektor głosu: SpeechBrain ECAPA `speechbrain/spkrec-ecapa-voxceleb` (192 wartości, jak `voice_embedding float[192]` w rozdz. 7.1);
  - wykrywanie mowy w próbce głosu: Silero VAD wbudowany w faster-whisper;
  - konwersja głosu: kNN-VC (WavLM-Large + vocoder HiFi-GAN, `torch.hub` `bshall/knn-vc`), a jako lżejsza metoda McAdams z losowym współczynnikiem (obie wymienia rozdz. 14);
  - dane osobowe w transkrypcji: wspólny moduł `velum_engine.pii` z M4 i nowa normalizacja liczb i znaków wypowiedzianych słowami.
- **Analiza mowy widzi wynik analizy obrazu.** Pipeline przekazuje do `AudioAnalyzer.analyze` ścieżki twarzy i czasy klatek, bo WF-19 łączy mówcę z twarzą reportera widoczną podczas wypowiedzi.
- **Render przetwarza dźwięk, gdy wybrano kategorię Głos.** Dekoduje ścieżkę dźwiękową, nakłada konwersję głosu i bip/ciszę, koduje w tym samym kodeku, z tą samą częstotliwością próbkowania, liczbą kanałów i zbliżoną przepływnością. Bez kategorii Głos dźwięk jest kopiowany pakietami jak w M3.

**Tech stack:** faster-whisper, sherpa-onnx, SpeechBrain, PyTorch (koła CPU z indeksu PyTorch), kNN-VC przez `torch.hub`, PyAV, numpy/scipy, Piper TTS (tylko testy), FastAPI, SQLAlchemy + Alembic.

**Specyfikacja:** dokumentacja wymagań zespołu (poza repo).
- **Wymagania:** WF-18, WF-19, WF-20, WF-21, WF-22 (C), WF-08 (kategoria Głos, T-04), WF-09 (profil z próbką głosu dla MP3), WF-42 (próbka głosu), NF-04, NF-05, NF-13 (część głosowa, test dymny), NF-22, NF-23.
- **Rozdziały:** 1.4 („WER → 90%”, modyfikacja głosu poza reporterem, nieodwracalność), 7.1 (`SpeechSegment`, `Word`, `voice_embedding float[192]`), 7.2 (kategoria wyłączona nie jest analizowana; MP3 tylko z profilem z próbką), 12 (ryzyka: hałas i nakładające się wypowiedzi, brak próbki głosu reportera), 14 (technologie).
- **Testy akceptacyjne:** T-04, T-10, T-23, T-24, T-28 (część głosowa). T-09 (WER) i T-11 (EER na zmienionym głosie) mają w M5 testy dymne, a pomiar na zbiorze testowym jest w M9.
- **Wcześniejsze dokumenty:** roadmapa `docs/plans/2026-12-04-roadmapa.md`, sekcja „Do rozważenia później” planu M3 (pkt 1: znak życia przez `progress`; pkt 3: wagi etapów) i planu M4 (pkt 3: czyszczenie danych w pamięci workera; pkt 7: liczby wypowiedziane słowami; pkt 9: lista licencji; pkt 10: zapisy decyzji).

## Przegląd M4 (PR #7) pod kątem M5

Stan `main` na 741f43f. Co z M4 dotyczy M5:

- **Błąd utajony w `backend/app/reporters.py`:** `load` odszyfrowuje `voice_enc` tą samą funkcją `_unseal`, która zawsze robi `reshape(-1, 512)`. Pierwszy profil z wektorem głosu (192 wartości) wywróci analizę każdego zadania z tym profilem. Naprawa w Task 10 (osobny rozmiar i AAD dla głosu).
- **`AudioAnalyzer.analyze` nie dostaje ścieżek twarzy**, a `analyze` w pipeline uruchamia obraz przed mową, więc wystarczy przekazać wynik dalej (Task 2).
- **Render kopiuje dźwięk pakietami** (`_render`), więc wycinanie słów i konwersja głosu wymagają nowej ścieżki kodowania dźwięku (Task 8).
- **`_Phases` dzieli postęp po równo** między obraz i mowę. Zostawiamy (M3 pkt 3), ale analiza mowy raportuje postęp po każdym fragmencie, więc znak życia jest regularny.
- **`VisionAnalyzer.config` trzyma odszyfrowane wektory profili do następnego zadania** (M4 pkt 3). `SpeechAnalyzer` czyści konfigurację i wektory w `finally`, a przy okazji to samo robi `VisionAnalyzer.finish` (Task 7).
- **Moduł `pii`** ma `find_pii` i `pii_words` z indeksami słów i pamięcią podręczną 4096 wpisów. Transkrypcja jest długa i niepowtarzalna, więc M5 wywołuje go na segmentach (różne klucze pamięci nie szkodzą, ale pamięć trzyma tekst: czyszczenie w Task 7).
- **Katalog `docs/decyzje/` nie istnieje** (M4 pkt 10). Task 1 go zakłada i zapisuje odstępstwa M4 i M5.

## Decyzje zakresu i odstępstwa od specyfikacji

- **Diaryzacja przez sherpa-onnx zamiast pakietu pyannote.audio** (decyzja zespołu z 2026-12-09). Potok `pyannote/speaker-diarization-community-1` wymaga konta Hugging Face, akceptacji warunków i tokenu przy budowie obrazu. sherpa-onnx uruchamia ten sam model segmentacji pyannote (3.0, MIT) w ONNX, a grupowanie mówców robi na wektorach WeSpeaker ResNet34; modele są pobierane z wydań `k2-fsa/sherpa-onnx` na GitHubie, bez tokenu. Biblioteka ma własny onnxruntime w paczce `sherpa-onnx-core`, więc nie zmienia wersji `onnxruntime` z M4. Parametry: `FastClusteringConfig(num_clusters=-1, threshold=VELUM_DIARIZATION_THRESHOLD)` (domyślnie 0,5), `min_duration_on=0.3`, `min_duration_off=0.5`. Odstępstwo od rozdz. 14 (pyannote.audio) zapisane w `docs/decyzje/0002-modele-mowy.md`; rozpoznanie reportera po głosie nadal używa SpeechBrain ECAPA, jak w specyfikacji.
- **Transkrypcja idzie fragmentami wyznaczonymi przez diaryzację.** Każda wypowiedź mówcy (tura) jest dzielona na fragmenty do 30 s, a dla każdego fragmentu:
  - język jest wykrywany przez `WhisperModel.detect_language` i zawężany do `pl` i `en` (WF-18: język dla każdego segmentu, WF-09: zmiana języka w trakcie nagrania); przy `language = pl` lub `en` w konfiguracji język jest narzucony;
  - transkrypcja ma `word_timestamps=True`, `vad_filter=False` (granice daje diaryzacja), `condition_on_previous_text=False` (halucynacje na długich nagraniach);
  - po każdym fragmencie analiza wywołuje `progress`, więc znak życia jest odnawiany co kilka–kilkanaście sekund (M3 pkt 1).
  - Mowa poza turami diaryzacji też jest transkrybowana (każdy fragment mowy VAD poza turami dłuższy niż 200 ms, czyli dwie zakładki VAD; zmienione w poprawkach przeglądu końcowego z 1 s), jako mówca `nieznany` traktowany jak osoba postronna (zasada ostrożności).
- **Segment (`SpeechSegment`) to fragment jednej tury jednego mówcy w jednym języku.** Nowe pole kontraktu i kolumna `speech_segments.language` (`pl` lub `en`) — rozdz. 7.1 go nie ma, a WF-18 wymaga języka segmentu; zapis w `docs/decyzje/`.
- **Rozpoznanie reportera po głosie (WF-19, T-23, T-24).**
  - Wektor mówcy to znormalizowana średnia wektorów ECAPA z jego tur (fragmenty 1,5–10 s, najwyżej 20 najdłuższych).
  - Podobieństwo cosinusowe z `ReporterProfile.voice` ≥ `VELUM_VOICE_ACCEPT` (domyślnie 0,50) → reporter. Poniżej → osoba postronna, głos zmieniony (zasada ostrożności, rozdz. 12). Próg do potwierdzenia na zbiorze klienta (M9).
- **Rozpoznanie reportera po twarzy w wideo (WF-19).** Gdy profil nie ma próbki głosu albo jej wynik jest poniżej progu, mówca jest reporterem, jeśli:
  - twarz reportera (ścieżka `is_reporter`) jest widoczna w co najmniej 80% czasu jego mowy, i
  - w czasie mowy każdego innego mówcy jest widoczna co najwyżej przez połowę tego udziału, i
  - żaden inny mówca nie spełnia pierwszego warunku dla tego samego reportera.

  W ujęciu z dwiema osobami w kadrze warunek nie rozstrzyga i reporter jest traktowany jak osoba postronna (głos zmieniony). To świadomy wybór: specyfikacja nie przewiduje wykrywania aktywnego mówcy (ruchu ust), a błąd w tę stronę nie ujawnia tożsamości. Ostrzeżenie w konfiguracji zadania (rozdz. 12) i wybór mówcy w przeglądzie to M6.
- **Dane osobowe w mowie (WF-20, NF-05).**
  - Przed `pii_words` słowa są normalizowane: liczebniki zapisane słowami (PL i EN) zamieniane na cyfry z zachowaniem indeksów słów, „małpa”/„at” → `@`, „kropka”/„dot” → `.` w sąsiedztwie e-maila (M4 pkt 7).
  - Słowo trafienia dostaje `is_pii = True`, `pii_type` z `PiiType` i `redacted = True`.
  - Słowa osób postronnych z prawdopodobieństwem Whispera poniżej `VELUM_ASR_UNSURE` (domyślnie 0,30) są wycinane jako `pii_type = "niezrozumiale"` (rozdz. 12: „wycinanie także niezrozumiałych fragmentów mówców postronnych do decyzji redaktora” — redaktor przywróci je w M6). Słowa reportera nie, bo reporter nie jest anonimizowany.
  - Wycinany jest przedział słowa poszerzony o 40 ms z każdej strony (czasy słów Whispera bywają przesunięte), w granicach segmentu.
- **Zmiana głosu (WF-21, NF-13).**
  - Zmieniany jest głos w każdej chwili, w której mówi ktoś inny niż reporter, także gdy reporter mówi równocześnie (nakładające się wypowiedzi: ochrona osoby postronnej ma pierwszeństwo). Bez zmian zostają tylko przedziały, w których mówi wyłącznie reporter, oraz cisza poza mową.
  - Metoda `VELUM_VOICE_METHOD`: `knnvc` (domyślnie) albo `mcadams`. kNN-VC zamienia cechy WavLM na najbliższe cechy głosu docelowego, więc nie jest przesunięciem wysokości tonu. Głos docelowy jest losowany dla każdego mówcy przy każdym renderze (`secrets.SystemRandom`) z puli 8 mówców LibriSpeech (CC BY 4.0), różnych dla różnych mówców zadania, o ile pula pozwala. Wynik kNN-VC ma 16 kHz i jest przepróbkowany do częstotliwości wejścia.
  - McAdams: współczynnik losowany z `[0,75; 0,90]` dla każdego mówcy przy każdym renderze. Lżejsza na CPU, słabsza wobec weryfikacji mówcy; do pomiaru NF-13 w M9.
  - Granice przedziałów są łączone przejściem 20 ms. Dźwięk wielokanałowy: przedział zmieniony jest zastępowany na wszystkich kanałach wynikiem konwersji z sumy kanałów.
- **Bip (WF-20)** to sinus 1 kHz o amplitudzie −12 dBFS z narastaniem i opadaniem po 5 ms; cisza to zera. Bip i cisza zastępują dźwięk wszystkich kanałów i są nakładane po konwersji głosu.
- **Kodowanie dźwięku wyniku.** AAC (`aac` z FFmpeg) albo MP3 (`libmp3lame`), ta sama częstotliwość próbkowania i układ kanałów, przepływność jak w wejściu (`bit_rate` strumienia), a gdy nieznana — 192 kb/s. Czas trwania wyniku różni się od wejścia o najwyżej jedną ramkę kodeka (padding enkodera).
- **Napisy i transkrypcja (WF-22, priorytet C).** Render zapisuje obok wyniku `result.srt` i `result.txt` z etykietami mówców `Reporter`, `Mówca 1`, `Mówca 2`, … i znacznikiem `[usunięto]` w miejscu każdego ciągu wyciętych słów. Pobieranie `GET /api/jobs/{id}/result/subtitles?format=srt|txt`. Pliki nie podlegają retencji, jak plik wynikowy (zawierają tylko wypowiedzi bez danych osobowych); usuwane razem z wynikiem.
- **Próbka głosu w profilu (WF-42, T-28).**
  - JSON z base64 (jak zdjęcia w M4, żeby nic nie trafiło na dysk): pole `voice` w `POST /api/reporters` i osobno `PUT /api/reporters/{id}/voice` (dodanie albo wymiana próbki istniejącego profilu).
  - Formaty WAV, MP3, M4A/AAC, do 20 MB po zdekodowaniu z base64, do 10 min; dekodowanie PyAV z `BytesIO`.
  - Co najmniej 30 s mowy według Silero VAD, inaczej 422 „Próbka głosu musi zawierać co najmniej 30 s mowy”.
  - Wektor ECAPA (średnia z fragmentów mowy po 3 s, znormalizowana) szyfrowany kluczem `reporter-profiles` z AAD `id ‖ b"voice"`, żeby szyfrogramów twarzy i głosu nie dało się zamienić.
- **Modele pobierane przy budowie obrazu** przez rozszerzone `python -m velum_engine.models fetch`: Whisper (`VELUM_WHISPER_MODEL`), segmentacja i wektory mówców sherpa-onnx, ECAPA, kNN-VC i cechy WavLM puli głosów docelowych (liczone przy pobraniu; nagrania LibriSpeech nie zostają w obrazie). Lokalnie `.models/` jak w M4; testy z modelami używają `VELUM_WHISPER_MODEL=tiny`.
- **PyTorch w wersji CPU** z indeksu `https://download.pytorch.org/whl/cpu` (`[tool.uv.index]` z `explicit = true` dla `torch` i `torchaudio`), bo wariant CUDA ma kilka GB, a zespół nie ma GPU. Wariant GPU jest poza M5 (jak w M4 pkt 1).
- **Testowe nagrania mowy** powstają syntezą mowy Piper TTS (MIT; głosy `pl_PL-gosia-medium`, `pl_PL-darkman-medium`, `en_US-lessac-medium`, `en_US-ryan-medium`), pobieraną do `.models/test-voices` tylko w testach (`dev`). Znany tekst daje transkrypcję wzorcową, a różne głosy — mówców do diaryzacji i rozpoznania. Prawdziwe nagrania (Common Voice, zbiór klienta) są w M9.

## Ograniczenia globalne

- **Kategorie (WF-08, rozdz. 7.2):** bez kategorii `glos` modele mowy nie są ładowane, `segments` jest puste, a render kopiuje dźwięk pakietami bez zmian (jak w M3). Dla MP3 działa tylko analiza mowy.
- **Reporter (WF-19, rozdz. 1.4):** mówca nierozpoznany = osoba postronna; reporterów może być kilku; reporter nie jest zmieniany ani wycinany poza danymi osobowymi z WF-20.
- **Język (WF-09, WF-18):** tylko `pl` i `en`; `auto` wykrywa język dla każdego segmentu.
- **Wynik (rozdz. 1.4, 7.3):** ten sam kontener i kodeki co wejście; obraz bez zmian względem M4; liczba klatek obrazu bez zmian.
- **Niezaszyfrowane dane tylko w pamięci** (rozdz. 7.2): ani dźwięk, ani próbka głosu, ani transkrypcja nie trafiają na dysk w postaci jawnej. Modele faster-whisper, sherpa-onnx i SpeechBrain dostają tablice numpy, nigdy ścieżki do plików tymczasowych.
- **Profile i audyt (WF-42, WF-43):** każda operacja na próbce głosu trafia do audytu bez imienia i nazwiska reportera.
- **Licencje (NF-23):** każda nowa paczka i model ma wpis w `docs/licencje.md` (segmentacja pyannote 3.0 i WeSpeaker z sherpa-onnx, WavLM, kNN-VC, LibriSpeech, Whisper, ECAPA, Piper — z zaznaczeniem, że Piper i jego głosy to tylko testy).
- **Komunikaty po polsku.** Ruff (`check` i `format --check`) bez błędów. Małe commity w formacie Conventional Commits na gałęzi `feat/m5-audio`. W łańcuchach poleceń zawsze `set -o pipefail`.

## Przegląd ryzyk

1. **Reporter i rozmówca mówią jednocześnie albo przerywają sobie.** Zmieniany jest głos całego przedziału nakładania (także reportera), a słowa z danymi osobowymi są wycinane niezależnie od mówcy. Test w Task 8 (`test_overlap_is_converted`).
2. **Mowa, której diaryzacja nie przypisała nikomu** (krótkie wtrącenie, szept, mówca w tle). Jest transkrybowana jako `nieznany`, a jej głos zmieniany. Test w Task 7 (`test_speech_outside_turns_is_bystander`).
3. **Dane osobowe wypowiedziane słowami albo rozbite przez ASR** („sześćset cztery sto dwadzieścia trzy…”, „jan kropka kowalski małpa gmail kropka com”, PESEL podawany parami cyfr). Normalizacja w Task 5 i testy na każdym z tych zapisów.
4. **Zmiana języka w trakcie nagrania przy `language = auto`** (pytanie po polsku, odpowiedź po angielsku). Każdy fragment ma własny język, a NER działa w języku segmentu. Test w Task 4 (`test_language_per_segment`) i Task 12.
5. **Bardzo długie albo bardzo ciche nagranie, nagranie bez mowy, MP3 mono 22,05 kHz.** Analiza nie wywraca się na pustej diaryzacji, render zachowuje parametry wejścia, a postęp nie zamiera dłużej niż kilkadziesiąt sekund. Testy w Task 7 (`test_no_speech_returns_empty`, `test_progress_called_per_chunk`) i Task 8 (`test_mp3_mono_22050_keeps_parameters`).

---

### Task 1: zależności, ustawienia audio, modele, licencje i zapisy decyzji

**Pliki:**
- Zmień: `engine/pyproject.toml`, `pyproject.toml` (indeks PyTorch CPU, grupa `dev` z `piper-tts`), `engine/velum_engine/models.py`, `engine/tests/conftest.py`, `engine/tests/test_models_fetch.py`, `docs/licencje.md`, `.env.example`
- Utwórz: `engine/velum_engine/audio/__init__.py`, `engine/velum_engine/audio/settings.py`, `engine/tests/test_audio_settings.py`, `docs/decyzje/README.md`, `docs/decyzje/0001-modele-wizji.md`, `docs/decyzje/0002-modele-mowy.md`, `docs/decyzje/0003-wersja-dokumentacji.md`

**Interfejsy:**
- Produkuje `velum_engine.audio.settings`:
  - `@dataclass(frozen=True) AudioSettings`:
    - `models_dir: Path`, `device: str = "cpu"`;
    - `whisper_model: str = "large-v3-turbo"`, `whisper_compute: str = "int8"`, `chunk_s: float = 30.0`;
    - `diarization_threshold: float = 0.5`, `voice_accept: float = 0.50`, `face_share: float = 0.80`, `asr_unsure: float = 0.30`;
    - `voice_method: str = "knnvc"` (`knnvc` albo `mcadams`), `redaction_pad_ms: int = 40`;
    - `beep_hz: float = 1000.0`, `beep_dbfs: float = -12.0`, `crossfade_ms: int = 20`.
  - `SAMPLE_RATE = 16_000` (wejście modeli mowy).
- Produkuje w `velum_engine.models`:
  - `fetch(models_dir: Path, *, whisper: str = "large-v3-turbo") -> None` — dodatkowo Whisper (`faster_whisper.download_model(whisper, output_dir=...)`), modele diaryzacji do `models_dir/sherpa` (`sherpa-onnx-pyannote-segmentation-3-0.tar.bz2` z wydania `speaker-segmentation-models`, rozpakowany `model.onnx`, oraz `wespeaker_en_voxceleb_resnet34_LM.onnx` z wydania `speaker-recongition-models` — pisownia nazwy wydania jak na GitHubie), ECAPA (`models_dir/speechbrain/ecapa`), kNN-VC (`torch.hub.load(..., trust_repo=True)` z `TORCH_HOME = models_dir/torch`) oraz cechy puli głosów (`models_dir/knnvc/targets/<id>.pt`, 8 mówców LibriSpeech `test-clean`, po ok. 5 min mowy każdy);
  - `whisper_dir(models_dir, name) -> Path`, `segmentation_path(models_dir) -> Path`, `speaker_embedding_path(models_dir) -> Path`, `ecapa_dir(models_dir) -> Path`, `knnvc_targets(models_dir) -> list[Path]`;
  - `missing(models_dir: Path, *, whisper: str = "large-v3-turbo") -> list[str]` obejmuje modele mowy;
  - CLI: `python -m velum_engine.models fetch <katalog> [--whisper NAZWA]`.
- Produkuje `engine/tests/conftest.py`: fixture `audio_models_dir` (pomija test, gdy brakuje modeli mowy, z komunikatem `python -m velum_engine.models fetch .models --whisper tiny`) i `tts` (`tts(text: str, voice: str) -> np.ndarray` 16 kHz mono, głosy Piper pobierane do `.models/test-voices`; test pomijany bez sieci i bez głosów).

- [x] **Krok 1:** testy:
  - `test_audio_settings_defaults`: wartości jak wyżej;
  - `test_missing_lists_speech_models(tmp_path)`: pusty katalog → lista zawiera `whisper/tiny`, `sherpa/segmentation`, `sherpa/embedding`, `ecapa`, `knnvc`;
  - `test_fetch_speech_is_idempotent` (`models`): drugi `fetch` nie zmienia `mtime` plików.
- [x] **Krok 2:** `uv run pytest engine/tests -q` → FAIL.
- [x] **Krok 3:** zależności silnika: `faster-whisper>=1.2`, `sherpa-onnx>=2.0`, `speechbrain>=1.1`, `torch>=2.9` i `torchaudio` z indeksu CPU, `scipy>=1.14`; grupa `dev`: `piper-tts`. `uv lock`, `uv sync`. Sprawdź, że `uv lock` nie dokłada drugiej wersji `numpy` ani `onnxruntime`.
- [x] **Krok 4:** `fetch` i `missing` dla modeli mowy; `.env.example` z `VELUM_WHISPER_MODEL`, `VELUM_DIARIZATION_THRESHOLD`, `VELUM_VOICE_METHOD`, `VELUM_VOICE_ACCEPT`.
- [x] **Krok 5:** `uv run python -m velum_engine.models fetch .models --whisper tiny`, potem `uv run pytest engine/tests -q` → PASS.
- [x] **Krok 6:** `docs/licencje.md`: faster-whisper (MIT), modele Whisper (MIT), CTranslate2 (MIT), sherpa-onnx (Apache-2.0), segmentacja pyannote 3.0 (MIT), WeSpeaker ResNet34 VoxCeleb (licencja z karty modelu WeSpeaker — sprawdzić przy dodawaniu), SpeechBrain (Apache-2.0), ECAPA VoxCeleb (Apache-2.0), PyTorch (BSD-3), kNN-VC (MIT), WavLM (MIT), LibriSpeech (CC BY 4.0), Piper i głosy (MIT/licencje głosów; tylko testy), oraz zależności przechodnie pominięte w M4 (M4 pkt 9).
- [x] **Krok 7:** `docs/decyzje/`: `README.md` (format: kontekst, decyzja, skutki; identyfikatory wymagań według wersji dokumentacji wskazanej w 0003), `0001-modele-wizji.md` (RapidOCR, tablice z open-image-models, `VELUM_VISION_STRIDE`, licencja InsightFace, podział ścieżki twarzy), `0002-modele-mowy.md` (sherpa-onnx zamiast pyannote.audio, fragmenty z diaryzacji, `speech_segments.language`, rozpoznanie po twarzy bez wykrywania ruchu ust, kNN-VC/McAdams, wycinanie niezrozumiałych słów, PyTorch CPU), `0003-wersja-dokumentacji.md`.
- [x] **Krok 8:** commity: `build(engine): dodaj biblioteki rozpoznawania mowy, diaryzacji i konwersji głosu`, `feat(engine): dodaj ustawienia analizy mowy i pobieranie modeli mowy`, `test(engine): syntezuj nagrania mowy do testów`, `docs: uzupełnij listę licencji o modele mowy`, `docs: dodaj zapisy decyzji M4 i M5`.

### Task 2: kontrakt — język segmentu, prawdopodobieństwo słowa i wynik obrazu dla analizy mowy

**Pliki:**
- Zmień: `engine/velum_engine/contract.py`, `engine/velum_engine/analyzers.py`, `engine/velum_engine/pipeline.py`, `engine/tests/test_contract.py`, `engine/tests/test_pipeline.py`

**Interfejsy:**
- Produkuje w `velum_engine.contract`:
  - `SpeechSegment.language: Language | None = None` (ostatnie pole; `pl` albo `en` po analizie);
  - `Word.probability: float | None = None` (ostatnie pole; nie trafia do API przeglądu, służy regule „niezrozumiałe”);
  - `@dataclass(frozen=True) VisualContext(tracks: tuple[Track, ...] = (), frame_ms: tuple[int, ...] = ())` — `frame_ms[i]` to czas prezentacji klatki `i` w ms (z `frame.time`), więc zmienne fps nie przesuwa dopasowania.
- Zmienia protokół: `AudioAnalyzer.analyze(self, source, info, config, progress, visual: VisualContext = VisualContext()) -> list[SpeechSegment]`. `NullAudioAnalyzer` przyjmuje nowy parametr.
- `pipeline.analyze` zbiera `frame_ms` podczas dekodowania obrazu i przekazuje `VisualContext(tuple(result.tracks), tuple(frame_ms))`; bez analizy obrazu — pusty kontekst.

- [x] **Krok 1:** testy:
  - `test_speech_segment_language_default_none`, `test_word_probability_default_none`;
  - `test_audio_analyzer_gets_tracks_and_frame_times`: atrapa analizatora obrazu zwraca jedną ścieżkę; atrapa mowy zapisuje `visual`; `len(visual.frame_ms) == frames`, `visual.frame_ms[1] - visual.frame_ms[0] == 40` przy 25 kl/s, a ścieżka jest ta sama;
  - `test_audio_analyzer_gets_empty_context_for_mp3`;
  - `test_frame_times_follow_variable_fps`: `make_media(pts=[0, 40, 120, 130])` → `frame_ms == (0, 40, 120, 130)`.
- [x] **Krok 2:** → FAIL.
- [x] **Krok 3:** implementacja; `analysis_store.save_result` zapisuje `Word` przez `asdict`, więc nowe pole trafia do szyfrogramu bez zmian w backendzie, a `load_segments` musi przyjąć stare słowa bez `probability` (wartość domyślna).
- [x] **Krok 4:** `uv run pytest -q` (silnik i backend) → PASS.
- [x] **Krok 5:** commity: `feat(engine): dodaj język segmentu i pewność słowa do kontraktu`, `feat(engine): przekazuj analizie mowy ścieżki twarzy i czasy klatek`.

### Task 3: dekodowanie dźwięku i diaryzacja

**Pliki:**
- Utwórz: `engine/velum_engine/audio/signal.py`, `engine/velum_engine/audio/diarization.py`, `engine/tests/test_audio_signal.py`, `engine/tests/test_audio_diarization.py`

**Interfejsy:**
- Produkuje `velum_engine.audio.signal`:
  - `load_mono(source: BinaryIO, rate: int = SAMPLE_RATE) -> np.ndarray` — pierwsza ścieżka dźwiękowa, suma kanałów, `float32` w `[-1, 1]`, przepróbkowana przez `av.AudioResampler`; tylko w pamięci;
  - `@dataclass(frozen=True) Turn(speaker: str, start_ms: int, end_ms: int)`;
  - `speech_spans(mono: np.ndarray, rate: int) -> list[tuple[int, int]]` — przedziały mowy w ms według Silero VAD z faster-whisper (`faster_whisper.vad.get_speech_timestamps`);
  - `uncovered(spans, turns, min_ms: int = 1000) -> list[tuple[int, int]]` — mowa poza turami, dłuższa niż `min_ms`.
- Produkuje `velum_engine.audio.diarization`:
  - `class Diarizer(settings: AudioSettings)` z `diarize(mono: np.ndarray, progress: Progress) -> list[Turn]`; `sherpa_onnx.OfflineSpeakerDiarization` z `OfflineSpeakerSegmentationPyannoteModelConfig(model=segmentation_path)` i `SpeakerEmbeddingExtractorConfig(model=speaker_embedding_path)` (`num_threads` z ustawień, `provider="cpu"`), parametry grupowania jak w sekcji decyzji; wejście `mono` (`float32`, 16 kHz); postęp przez `callback(processed, total)` metody `process` (zwraca 0); segmenty wyniku `sorted_by_start_time()` z `start`, `end` (s) i `speaker` (int); etykiety mówców `S1`, `S2`, … w kolejności pierwszej wypowiedzi.

- [x] **Krok 1:** testy:
  - `test_load_mono_resamples_and_mixes`: `make_media` z sinusem 440 Hz w stereo 48 kHz (rozszerz `make_media` o parametr `tone_hz`) → długość `≈ duration × 16000` (±1 ramka AAC), dominująca częstotliwość FFT 440 ± 5 Hz;
  - `test_load_mono_mp3`: MP3 mono 22 050 Hz → ten sam warunek;
  - `test_uncovered_ignores_short_gaps`: przedziały mowy `[(0, 5000), (6000, 9000)]`, tury `[(0, 5000)]` → `[(6000, 9000)]`; z `min_ms=4000` → `[]`;
  - `test_diarize_two_voices` (`models`, `tts`): tekst A głosem `gosia`, B głosem `darkman`, znowu A → 2 mówców, `S1` w obu turach A, granice tur ±500 ms;
  - `test_diarize_silence` (`models`): 10 s ciszy → `[]`;
  - `test_diarize_reports_progress` (`models`): atrapa `progress` wywołana co najmniej 2 razy.
- [x] **Krok 2:** → FAIL.
- [x] **Krok 3:** implementacja.
- [x] **Krok 4:** → PASS.
- [x] **Krok 5:** commity: `feat(audio): dekoduj ścieżkę dźwiękową do pamięci i wykrywaj mowę`, `feat(audio): dziel nagranie na mówców (sherpa-onnx)`.

### Task 4: transkrypcja z językiem segmentu

**Pliki:**
- Utwórz: `engine/velum_engine/audio/transcription.py`, `engine/tests/test_audio_transcription.py`

**Interfejsy:**
- Konsumuje: `Turn`, `AudioSettings`, `Language`.
- Produkuje `velum_engine.audio.transcription`:
  - `chunks(turns: list[Turn], max_ms: int) -> list[Turn]` — tury dłuższe niż `max_ms` podzielone na równe części;
  - `class Transcriber(settings: AudioSettings)` z `transcribe(mono: np.ndarray, turns: list[Turn], language: Language, progress: Progress) -> list[SpeechSegment]`:
    - `WhisperModel(whisper_dir(...), device=settings.device, compute_type=settings.whisper_compute)`;
    - język fragmentu: przy `pl`/`en` narzucony, przy `auto` — `detect_language` na fragmencie i wybór większego prawdopodobieństwa z `pl` i `en`;
    - `word_timestamps=True`, `vad_filter=False`, `condition_on_previous_text=False`, `beam_size=5`;
    - czasy słów przesunięte o początek fragmentu, przycięte do granic fragmentu; `Word.probability` z modelu; `is_reporter=False` (ustala Task 6);
    - fragment bez słów nie daje segmentu;
    - `progress(done / len(chunks))` po każdym fragmencie.

- [x] **Krok 1:** testy:
  - `test_chunks_split_long_turns`: tura 0–70 000 ms przy `max_ms=30000` → 3 części po ok. 23 333 ms, bez przerw i nakładania;
  - `test_words_shifted_to_turn_time` (atrapa modelu): słowo 0,5–0,9 s w fragmencie od 10 s → `start_ms=10500`, `end_ms=10900`;
  - `test_auto_language_limited_to_pl_en` (atrapa `detect_language` zwracająca `de` 0,6, `en` 0,3, `pl` 0,1) → `en`;
  - `test_language_per_segment` (`models`, `tts`): zdanie polskie głosem `gosia`, potem angielskie głosem `lessac`, `language=auto` → segmenty `pl` i `en` w tej kolejności;
  - `test_transcript_matches_text` (`models`, `tts`, Whisper `tiny`): WER zdania „Nazywam się Jan Kowalski i mieszkam w Krakowie.” po normalizacji wielkości liter i interpunkcji ≤ 0,35 (test dymny T-09; próg dla `tiny` i syntezy, pomiar NF-04 w M9);
  - `test_progress_per_chunk` (atrapa): 3 fragmenty → 3 wywołania `progress`.
- [x] **Krok 2:** → FAIL.
- [x] **Krok 3:** implementacja.
- [x] **Krok 4:** → PASS.
- [x] **Krok 5:** commity: `feat(audio): transkrybuj fragmenty tur z czasami słów (faster-whisper)`, `feat(audio): rozpoznawaj język każdego segmentu`.

### Task 5: dane osobowe w transkrypcji

**Pliki:**
- Utwórz: `engine/velum_engine/audio/spoken.py`, `engine/velum_engine/audio/redaction.py`, `engine/tests/test_audio_spoken.py`, `engine/tests/test_audio_redaction.py`

**Interfejsy:**
- Konsumuje: `pii_words`, `find_pii`, `PiiType` (M4), `SpeechSegment`, `Word`.
- Produkuje `velum_engine.audio.spoken`:
  - `normalize(words: Sequence[str], language: Language) -> list[str]` — ta sama długość co wejście (indeksy słów zachowane); słowo-liczebnik zamienione na cyfry, a ciąg liczebników tworzący jedną liczbę daje cyfry w pierwszym słowie i pusty napis w kolejnych; „małpa”/„at” → `@`, „kropka”/„dot” → `.` tylko między dwoma słowami, z których prawe kończy się domeną albo kolejnym „kropka”/„dot”.

  Składanie liczebników (PL i EN): wartości słów sumowane, dopóki kolejne słowo ma niższy rząd niż poprzednie (`sześćset` + `cztery` = 604, `twenty` + `three` = 23); słowo o rzędzie nie niższym zaczyna nową liczbę (`sześćset cztery sto dwadzieścia trzy` → `604`, `123`). „Zero”, „oh” jako cyfra 0. Tysiące mnożą (`dwa tysiące pięć` → 2005). Formy fleksyjne polskie (`pierwszego`, `trzeciego`, `dwudziestego`) dla dat urodzenia.
- Produkuje `velum_engine.audio.redaction`:
  - `mark_pii(segments: list[SpeechSegment], settings: AudioSettings) -> None` — dla każdego segmentu `pii_words(normalize(...), segment.language)` i `find_pii` dla typów; słowa trafień: `is_pii=True`, `pii_type=<PiiType>`, `redacted=True`; w segmentach osób postronnych słowa z `probability < asr_unsure` dostają `pii_type="niezrozumiale"`, `is_pii=True`, `redacted=True`. Dane szukane w całej turze mówcy (segmenty sąsiednie tego samego mówcy łączone), żeby numer przecięty granicą fragmentu był wykryty.
  - `redacted_spans(segments, pad_ms: int) -> list[tuple[int, int]]` — przedziały do wycięcia, poszerzone i złączone.

- [x] **Krok 1:** testy (`spoken`):
  - `test_polish_phone_in_words`: „mój numer to sześćset cztery sto dwadzieścia trzy czterysta pięćdziesiąt sześć” → słowa liczbowe `604`, `123`, `456`, pozostałe bez zmian, długość wejścia;
  - `test_digits_in_pairs`: „dziewięćdziesiąt dwa zero sześć dwadzieścia trzy …” (PESEL parami) → cyfry; `pii_words` po normalizacji wskazuje wszystkie słowa numeru;
  - `test_english_numbers`: „six oh four one two three” → `6`, `0`, `4`, `1`, `2`, `3`;
  - `test_spoken_email`: „jan kropka kowalski małpa gmail kropka com” → `find_pii` daje `EMAIL` na wszystkich słowach;
  - `test_birth_date_in_words`: „urodziłem się pierwszego lutego tysiąc dziewięćset osiemdziesiątego” → `DATA_URODZENIA`;
  - `test_plain_words_untouched`: „kropka nad i” bez e-maila → bez zmian.
- [x] **Krok 2:** testy (`redaction`):
  - `test_t10_name_address_phone` (T-10): segment ze słowami „Nazywam się Anna Nowak, mieszkam na ul. Długiej 5 w Krakowie, mój telefon 604 123 456” → wycięte imię i nazwisko, adres i numer (cztery dane), słowa „Nazywam”, „mieszkam” nie;
  - `test_number_split_across_segments`: PESEL rozcięty między dwa segmenty tego samego mówcy → wszystkie słowa wycięte;
  - `test_unsure_words_bystander_only`: słowo z `probability=0.1` → wycięte u osoby postronnej, nie u reportera;
  - `test_redacted_spans_padded_and_merged`: słowa 1000–1200 i 1250–1400, `pad_ms=40` → `[(960, 1440)]`.
- [x] **Krok 3:** → FAIL.
- [x] **Krok 4:** implementacja.
- [x] **Krok 5:** → PASS.
- [x] **Krok 6:** commity: `feat(audio): zamieniaj liczby i znaki wypowiedziane słowami na zapis do wykrywania danych`, `feat(audio): oznaczaj dane osobowe w transkrypcji do wycięcia`, `feat(audio): wycinaj niezrozumiałe wypowiedzi osób postronnych`.

### Task 6: rozpoznanie reportera po głosie i po twarzy

**Pliki:**
- Utwórz: `engine/velum_engine/audio/voice.py`, `engine/velum_engine/audio/reporters.py`, `engine/tests/test_audio_voice.py`, `engine/tests/test_audio_reporters.py`

**Interfejsy:**
- Konsumuje: `Turn`, `VisualContext`, `ReporterProfile.voice` (`(192,)`, znormalizowany), `TrackCategory.TWARZ`.
- Produkuje `velum_engine.audio.voice`:
  - `VOICE_DIM = 192`;
  - `class VoiceEmbedder(settings: AudioSettings)` z `embed(mono: np.ndarray, spans: list[tuple[int, int]]) -> np.ndarray | None` — ECAPA (`EncoderClassifier.from_hparams(source=ecapa_dir, savedir=ecapa_dir)`) na fragmentach 1,5–10 s (dłuższe dzielone, krótsze pomijane), najwyżej 20 najdłuższych, średnia znormalizowana; `None`, gdy brak fragmentu ≥ 1,5 s;
  - `embed_sample(mono: np.ndarray) -> tuple[np.ndarray, float]` — wektor próbki i sekundy mowy według VAD (dla profilu, Task 10).
- Produkuje `velum_engine.audio.reporters`:
  - `reporter_speakers(turns: list[Turn], voices: dict[str, np.ndarray | None], profiles: Sequence[ReporterProfile], visual: VisualContext, settings: AudioSettings) -> set[str]` — mówcy uznani za reportera: najpierw głos (`max(profile.voice @ v) >= voice_accept` dla profili z głosem), potem twarz według reguły z sekcji decyzji (`face_share`, czas widoczności liczony z `frame_ms` i ramek ścieżek `is_reporter`).

- [x] **Krok 1:** testy (`reporters`, na wektorach syntetycznych i atrapach ścieżek):
  - `test_voice_match_marks_reporter`: wektor mówcy S2 równy wektorowi profilu → `{"S2"}`;
  - `test_voice_below_threshold_is_bystander`: podobieństwo 0,49 → `set()`;
  - `test_face_visible_while_speaking` (T-24 odwrotnie: reporter w kadrze): ścieżka reportera w klatkach tury S1, nie w turach S2 → `{"S1"}`;
  - `test_two_shot_is_ambiguous`: twarz reportera widoczna przez cały czas mowy S1 i S2 → `set()`;
  - `test_offscreen_reporter_needs_voice` (T-24): twarz reportera niewidoczna, profil z głosem pasującym do S1 → `{"S1"}`; ten sam przypadek bez głosu w profilu → `set()`;
  - `test_several_reporters`: dwa profile, dwóch mówców dopasowanych → oba.
- [x] **Krok 2:** testy (`voice`, `models`, `tts`):
  - `test_same_voice_similar`: dwa różne zdania głosem `gosia` → podobieństwo ≥ 0,60;
  - `test_different_voices_dissimilar`: `gosia` i `darkman` → < 0,40;
  - `test_short_speech_returns_none`: 1 s mowy → `None`.
- [x] **Krok 3:** → FAIL.
- [x] **Krok 4:** implementacja. Progi z testów `voice` zanotuj w `docs/decyzje/0002-modele-mowy.md` (zmierzone wartości na syntezie).
- [x] **Krok 5:** → PASS.
- [x] **Krok 6:** commity: `feat(audio): licz wektory głosu ECAPA`, `feat(audio): rozpoznawaj reportera po próbce głosu`, `feat(audio): łącz mówcę z twarzą reportera widoczną podczas wypowiedzi`.

### Task 7: analizator mowy

**Pliki:**
- Utwórz: `engine/velum_engine/audio/analyzer.py`, `engine/tests/test_audio_analyzer.py`
- Zmień: `engine/velum_engine/vision/analyzer.py` (czyszczenie `config` w `finish`), `engine/velum_engine/pii.py` (`clear_cache()`), `engine/tests/test_vision_analyzer.py`, `engine/tests/test_pii.py`

**Interfejsy:**
- Konsumuje: Task 3–6.
- Produkuje `velum_engine.audio.analyzer.SpeechAnalyzer(settings, *, diarizer=None, transcriber=None, embedder=None)` (fabryki bez argumentów, modele tworzone raz na proces przy pierwszym użyciu), implementuje `AudioAnalyzer`:
  1. `load_mono` (postęp 0–5%);
  2. diaryzacja (5–30%), dopisanie tur `nieznany` z `uncovered(speech_spans(...), turns)`;
  3. transkrypcja (30–90%);
  4. wektory głosu mówców i `reporter_speakers` tylko wtedy, gdy `config.reporters` niepuste; `SpeechSegment.is_reporter` dla segmentów tych mówców; `nieznany` nigdy nie jest reporterem;
  5. `mark_pii` (90–100%);
  6. w `finally`: usunięcie referencji do dźwięku, konfiguracji i wektorów profili, `pii.clear_cache()`.
- `pii.clear_cache() -> None` czyści pamięć `_candidates` (M4 pkt 3); `VisionAnalyzer.finish` usuwa `self.config` i również woła `clear_cache()`.

- [x] **Krok 1:** testy (atrapy modeli):
  - `test_segments_have_language_and_speaker`;
  - `test_speech_outside_turns_is_bystander`: atrapa VAD z mową poza turami → segment `nieznany`, `is_reporter=False`;
  - `test_no_speech_returns_empty`: pusta diaryzacja i VAD → `[]`, bez wywołania transkrypcji;
  - `test_progress_called_per_chunk`: postęp rośnie i jest wywoływany co najmniej raz na fragment;
  - `test_reporter_voice_skipped_without_profiles`: brak profili → embedder nie jest wołany;
  - `test_state_cleared_after_analyze`: po `analyze` (także po wyjątku w transkrypcji) analizator nie trzyma `config` ani dźwięku, a pamięć `pii` jest pusta;
  - `test_vision_finish_clears_config` (w `test_vision_analyzer.py`).
- [x] **Krok 2:** → FAIL.
- [x] **Krok 3:** implementacja.
- [x] **Krok 4:** → PASS.
- [x] **Krok 5:** commity: `feat(audio): analizuj mowę: diaryzacja, transkrypcja, reporter i dane osobowe`, `fix(engine): czyść dane zadania w pamięci workera po analizie`.

### Task 8: render dźwięku — bip, cisza i kodowanie w kodeku wejścia

**Pliki:**
- Utwórz: `engine/velum_engine/audio/render.py`, `engine/tests/test_audio_render.py`
- Zmień: `engine/velum_engine/pipeline.py` (`render`, `_render`), `engine/tests/test_pipeline.py`

**Interfejsy:**
- Produkuje protokół `velum_engine.audio.conversion.VoiceConverter` (sygnatura w Task 9; implementacje dochodzą w Task 9, a testy tego zadania używają atrapy, która np. odwraca fazę sygnału).
- Produkuje `velum_engine.audio.render`:
  - `@dataclass(frozen=True) AudioEdit(redacted: tuple[tuple[int, int], ...], converted: tuple[tuple[str, int, int], ...], style: AudioRedaction)` — przedziały w ms; `converted` to (mówca, początek, koniec);
  - `plan_edit(segments: list[SpeechSegment], style: AudioRedaction, settings: AudioSettings) -> AudioEdit` — `redacted` z `redacted_spans`; `converted` to przedziały mowy osób postronnych (także `nieznany`) bez przycinania do reportera przy nakładaniu;
  - `apply(samples: np.ndarray, rate: int, edit: AudioEdit, converter: VoiceConverter | None, settings: AudioSettings) -> np.ndarray` — `samples` ma kształt `(kanały, n)`, `float32`; najpierw konwersja (Task 9), potem bip/cisza; przejścia `crossfade_ms`.
- Zmienia `pipeline.render(source, info, tracks, style, dst, *, preset, progress, segments: list[SpeechSegment] | None = None, audio_redaction: AudioRedaction = AudioRedaction.BIP, voice: Callable[[], VoiceConverter] | None = None)`:
  - `segments is None` (kategoria Głos wyłączona) → dźwięk kopiowany pakietami jak w M3;
  - inaczej: cały dźwięk dekodowany do pamięci (30 min stereo 48 kHz `float32` ≈ 690 MB — zaakceptowane na serwerze 64 GB; przy 3 renderach naraz zob. ryzyko w „Do rozważenia później”), `apply`, kodowanie enkoderem kodeka wejścia z `sample_rate`, `layout` i `bit_rate` wejścia, mux z obrazem;
  - postęp: obraz 0–80%, dźwięk 80–100% (dla MP3 całość to dźwięk).

- [x] **Krok 1:** testy:
  - `test_beep_replaces_word`: sinus 300 Hz, przedział 1000–1500 ms, `BIP` → w przedziale dominuje 1000 Hz, poza nim 300 Hz;
  - `test_silence_replaces_word`: `CISZA` → RMS w przedziale < −60 dBFS;
  - `test_overlap_is_converted`: reporter 0–4000, osoba postronna 3000–6000 → `converted` obejmuje 3000–6000 (nakładanie należy do osoby postronnej);
  - `test_reporter_only_untouched`: przedziały samego reportera identyczne bit w bit przed kodowaniem;
  - `test_render_aac_keeps_parameters` (`make_media` z dźwiękiem 48 kHz stereo): wynik AAC 48 kHz stereo, czas trwania ±1 ramka, liczba klatek obrazu bez zmian;
  - `test_mp3_mono_22050_keeps_parameters`: MP3 mono 22 050 Hz → to samo w wyniku, `libmp3lame`;
  - `test_t04_voice_only_no_video_masks` (T-04): zadanie tylko z kategorią Głos → ramki obrazu wyniku równe wejściu (po dekodowaniu, z tolerancją kodeka jak w M3), dźwięk zmieniony w przedziale mowy osoby postronnej;
  - `test_voice_category_off_copies_audio`: `segments=None` → pakiety dźwięku identyczne jak w wejściu.
- [x] **Krok 2:** → FAIL.
- [x] **Krok 3:** implementacja.
- [x] **Krok 4:** → PASS.
- [x] **Krok 5:** commity: `feat(audio): zastępuj wycięte słowa bipem albo ciszą`, `feat(engine): koduj zmieniony dźwięk w kodeku i parametrach wejścia`.

### Task 9: konwersja głosu (kNN-VC i McAdams)

**Pliki:**
- Utwórz: `engine/velum_engine/audio/conversion.py`, `engine/tests/test_audio_conversion.py`

**Interfejsy:**
- Produkuje `velum_engine.audio.conversion`:
  - protokół z Task 8, `class VoiceConverter(Protocol)`: `convert(mono16k: np.ndarray, speaker: str) -> np.ndarray` (16 kHz, ta sama długość ±10 ms, dopełniana albo przycinana do wejścia);
  - `class KnnVcConverter(settings: AudioSettings)` — model z `torch.hub` (`TORCH_HOME` w `models_dir/torch`, `source="local"`, bez sieci), głos docelowy dla mówcy losowany przy pierwszym `convert` z `knnvc_targets` przez `secrets.SystemRandom`, różny dla różnych mówców, dopóki pula pozwala, `topk=4`; długie przedziały przetwarzane w kawałkach do 30 s z zakładką 0,5 s;
  - `class McAdamsConverter(settings: AudioSettings)` — ramki 20 ms z zakładką 50%, LPC rzędu 20, bieguny zespolone o kącie `φ` przesunięte na `φ^α`, `α` losowane z `[0,75; 0,90]` dla każdego mówcy przez `secrets.SystemRandom`, synteza overlap-add;
  - `make_converter(settings: AudioSettings) -> VoiceConverter` według `voice_method`.
- `apply` z Task 8 wycina przedziały `converted`, przepróbkowuje do 16 kHz, konwertuje i wraca do częstotliwości wejścia.

- [x] **Krok 1:** testy:
  - `test_mcadams_changes_spectrum_keeps_length`: zdanie z `tts` (albo sygnał z formantami, gdy brak sieci) → ta sama długość, inny przebieg widma (korelacja log-widm < 0,9);
  - `test_parameter_is_random_per_render`: dwa konwertery dla tego samego mówcy → różne `α` (z ustalonym ziarnem atrapy losowania do testu deterministycznego);
  - `test_speakers_get_different_targets` (`KnnVcConverter` z atrapą modelu): mówcy S1 i S2 → różne głosy docelowe;
  - `test_knnvc_hides_speaker` (`models`, `tts`; test dymny NF-13 i T-11): podobieństwo ECAPA między oryginałem `gosia` a jego konwersją < `voice_accept`, a między dwiema konwersjami różnych zdań `gosia` z różnymi głosami docelowymi — także < `voice_accept`;
  - `test_knnvc_keeps_intelligibility` (`models`, `tts`): WER Whispera `tiny` na konwersji ≤ WER na oryginale + 0,25 (WF-21: zrozumiałość; pomiar w M9);
  - `test_knnvc_offline` (`models`): `convert` z `HF_HUB_OFFLINE=1` i zablokowanym `socket.connect` działa.
- [x] **Krok 2:** → FAIL.
- [x] **Krok 3:** implementacja.
- [x] **Krok 4:** → PASS.
- [x] **Krok 5:** commity: `feat(audio): zmieniaj głos metodą McAdamsa z losowym współczynnikiem`, `feat(audio): zmieniaj głos konwersją kNN-VC do losowego głosu docelowego`.

### Task 10: próbka głosu w profilu reportera

**Pliki:**
- Zmień: `backend/app/reporters.py`, `backend/app/api/reporters.py`, `backend/app/audit.py`, `backend/tests/test_reporters_service.py`, `backend/tests/test_reporters_api.py`, `backend/tests/test_deploy_limits.py`, `deploy/Caddyfile`

**Interfejsy:**
- Konsumuje: `VoiceEmbedder.embed_sample` (Task 6), `load_mono` (Task 3).
- Produkuje w `app.reporters`:
  - `_seal(keys, profile_id, vectors, kind: str)` / `_unseal(keys, profile_id, token, dim: int, kind: str)` — AAD `id ‖ kind`, `kind ∈ {"face", "voice"}`; wektory twarzy zapisane w M4 (AAD = samo `id`) odczytywane dalej: wersja szyfrogramu `\x02` dla nowego AAD, `\x01` jak dotąd;
  - `set_voice(db, keys, profile: ReporterProfile, vector: np.ndarray) -> None`;
  - `load` zwraca `voice` o kształcie `(192,)`.
- Produkuje w API:
  - `ReporterCreate.voice: str | None` (base64), `PUT /api/reporters/{id}/voice` z `{"voice": "<base64>"}` → 200 `ReporterOut`;
  - `ReporterOut.has_voice: bool`;
  - komunikaty 422: „Próbka głosu musi zawierać co najmniej 30 s mowy”, „Nieobsługiwany format próbki głosu (WAV, MP3, M4A)”, „Próbka głosu jest za duża (maks. 20 MB)”, „Próbka głosu jest za długa (maks. 10 min)”;
  - audyt `reporter.voice_set` z `{"speech_s": <int>}`, bez nazwy profilu;
  - `MAX_BODY_BYTES` powiększone o próbkę w base64; Caddy: limit `/api/reporters*` podniesiony odpowiednio, `test_deploy_limits` go sprawdza.
- Kolejność jak w M4: sesja i rola przed wczytaniem treści.

- [x] **Krok 1:** testy (backend, atrapa embeddera):
  - `test_voice_roundtrip`: `set_voice` → `load` zwraca wektor `(192,)` równy zapisanemu (naprawa błędu `reshape(-1, 512)`);
  - `test_face_and_voice_ciphertexts_not_swappable`: podmiana `voice_enc` na `face_enc` → błąd odszyfrowania;
  - `test_old_face_ciphertext_still_loads`: szyfrogram w wersji `\x01` czytany;
  - `test_create_with_voice` (T-28): 3 zdjęcia i próbka → 201, `has_voice=True`; w bazie tylko szyfrogramy; próbka nie trafia na dysk (jak w M4: wyszukiwanie fragmentu bajtów w `tmp_path` i katalogu tymczasowym);
  - `test_voice_too_short`: 20 s mowy → 422 z komunikatem;
  - `test_put_voice_requires_admin`: operator i redaktor → 403, bez wczytania treści;
  - `test_mp3_job_accepts_profile_with_voice` (T-23): partia z MP3 i profilem z głosem → zadanie przyjęte; profil bez głosu → „Profil reportera bez próbki głosu” (jak w M4).
- [x] **Krok 2:** → FAIL.
- [x] **Krok 3:** implementacja (embedder głosu w procesie API ładowany przy pierwszym użyciu, jak `get_photo_embedder`).
- [x] **Krok 4:** → PASS.
- [x] **Krok 5:** commity: `fix(reporters): odszyfrowuj wektor głosu we właściwym rozmiarze`, `feat(reporters): szyfruj wektory twarzy i głosu z rozróżnieniem w AAD`, `feat(api): przyjmuj próbkę głosu reportera`, `build(deploy): podnieś limit treści dla próbki głosu`.

### Task 11: mowa w workerze, render z transkrypcją, napisy i migracja

**Pliki:**
- Utwórz: `backend/migrations/versions/0006_speech_language_subtitles.py`, `engine/velum_engine/audio/subtitles.py`, `engine/tests/test_audio_subtitles.py`
- Zmień: `backend/app/config.py` (`audio_settings()`), `backend/app/processing.py`, `backend/app/models/analysis.py`, `backend/app/models/result.py`, `backend/app/analysis_store.py`, `backend/app/api/jobs.py`, `docker-compose.yml`, testy backendu (`test_processing.py`, `test_jobs_api.py`, `test_config.py`)

**Interfejsy:**
- Produkuje `velum_engine.audio.subtitles`:
  - `speaker_labels(segments) -> dict[str, str]` — reporter → „Reporter”, pozostali → „Mówca 1”, „Mówca 2”, … w kolejności pierwszej wypowiedzi;
  - `to_srt(segments) -> str`, `to_text(segments) -> str` — ciąg wyciętych słów (`redacted=True`) zastąpiony jednym `[usunięto]`; napisy po najwyżej 2 linie po 42 znaki i najwyżej 6 s.
- Migracja 0006: `speech_segments.language` (enum `language`, nullable), `result_files.subtitles_path` (`String(512)`, nullable).
- `Settings`: `whisper_model`, `voice_method` (`knnvc`|`mcadams`, walidacja), `voice_accept` w `[0, 1]`, `asr_unsure` w `[0, 1]`; `audio_settings() -> AudioSettings`.
- `processing.default_analyzers()` zwraca `(VisionAnalyzer, SpeechAnalyzer)`, oba raz na proces.
- `run_render`: dla zadań z kategorią `glos` — `load_segments`, `render(..., segments=..., audio_redaction=job.audio_redaction, voice=lambda: make_converter(...))`, zapis `result.srt` i `result.txt` w katalogu próby; `ResultFile.subtitles_path`.
- `GET /api/jobs/{id}/result/subtitles?format=srt|txt` — te same uprawnienia co pobranie wyniku, audyt `result.subtitles_downloaded`; 404, gdy zadanie bez mowy. `DELETE .../result` usuwa też napisy.
- `analysis_store` zapisuje `language`.
- `docker-compose.yml` przekazuje `VELUM_WHISPER_MODEL`, `VELUM_VOICE_METHOD`, `VELUM_VOICE_ACCEPT`, `VELUM_ASR_UNSURE`.

- [x] **Krok 1:** testy:
  - `test_srt_marks_redactions`: „mój PESEL to [usunięto] dziękuję” zamiast numeru; kolejne wycięte słowa → jeden znacznik;
  - `test_labels_do_not_leak_names`: etykiety to tylko „Reporter” i „Mówca N”;
  - `test_render_job_with_voice_writes_subtitles` (atrapy analizatorów, Postgres): po renderze istnieją `result.srt` i `result.txt`, a pobranie zwraca treść z `[usunięto]`;
  - `test_subtitles_require_result_permission`: inny operator → 404 jak przy wyniku;
  - `test_segment_language_persisted`;
  - `test_settings_voice_method_validated`: `VELUM_VOICE_METHOD=pitch` → błąd konfiguracji.
- [x] **Krok 2:** → FAIL.
- [x] **Krok 3:** implementacja.
- [x] **Krok 4:** `uv run pytest -q` → PASS; `alembic upgrade head` i `downgrade -1` na czystej bazie.
- [x] **Krok 5:** commity: `feat(db): zapisuj język segmentu i napisy wyniku`, `feat(audio): twórz napisy i transkrypcję ze znacznikami [usunięto]`, `feat(jobs): analizuj mowę i zmieniaj dźwięk w workerze`, `feat(api): udostępniaj napisy wyniku`, `build(deploy): przekazuj ustawienia analizy mowy do kontenerów`.

### Task 12: test całościowy na prawdziwych modelach

**Pliki:**
- Utwórz: `engine/tests/test_audio_end_to_end.py`

**Interfejsy:**
- Konsumuje: `analyze` i `render` z pipeline, `SpeechAnalyzer`, `VisionAnalyzer`, `make_converter`, `tts`, generatory z `engine/tests/assets.py`.

- [x] **Krok 1:** testy (`models`, Whisper `tiny`, `VELUM_VOICE_METHOD=knnvc`):
  - `test_t23_mp3_reporter_and_two_speakers` (T-23): MP3 z reporterem (`gosia`, profil z 30 s innych zdań tym samym głosem) i dwoma rozmówcami (`darkman`, `lessac`) → po renderze podobieństwo ECAPA fragmentów reportera do profilu ≥ `voice_accept`, a rozmówców do ich oryginałów < `voice_accept`;
  - `test_t10_spoken_pii_cut` (T-10): rozmówca mówi imię, nazwisko, adres i telefon → po renderze z `BIP` w przedziałach tych słów dominuje 1 kHz, a transkrypcja wyniku (Whisper na wyniku) nie zawiera nazwiska ani numeru;
  - `test_t24_offscreen_reporter_video` (T-24): MP4 z twarzą rozmówcy (zdjęcie z M4) i głosem reportera spoza kadru → reporter rozpoznany po próbce, głos niezmieniony;
  - `test_language_switch_auto`: pytanie po polsku, odpowiedź po angielsku, `language=auto` → segmenty `pl` i `en`, e-mail po angielsku wycięty;
  - `test_t04_voice_only` (T-04): MP4 tylko z kategorią Głos → brak ścieżek obrazu, głos rozmówcy zmieniony.
- [x] **Krok 2:** uruchom; zanotuj czasy analizy i renderu na CPU (do „Realizacji”).
- [x] **Krok 3:** commit: `test(audio): sprawdzaj analizę mowy i render na prawdziwych modelach`.

### Task 13: wdrożenie i weryfikacja na działającym stosie

**Pliki:**
- Zmień: `deploy/backend.Dockerfile`, `docker-compose.yml` (sekret budowania), `README.md`, ten plan (sekcja „Realizacja”)

- [x] **Krok 1:** Dockerfile: `fetch` modeli mowy, `TORCH_HOME`, `HF_HUB_OFFLINE=1` w obrazie, `libsndfile1` jeśli wymagany; cechy puli głosów i modele czytelne dla `velum` (uid 1000). Rozmiar obrazu przed i po (do „Realizacji”).
- [x] **Krok 2:** `docker compose build`, stos z nowym kluczem głównym; skrypt `httpx` poza repozytorium (jak w M4):
  - profil z 3 zdjęciami i próbką 20 s → 422; z próbką 40 s → 201, `has_voice`; w bazie i na dysku brak nagrania (wyszukiwanie fragmentu bajtów, jak w M4);
  - T-23: zadanie MP3 z profilem bez głosu → odrzucone; z głosem → `do_przegladu`, po zatwierdzeniu wynik MP3 z tym samym kodekiem, częstotliwością i liczbą kanałów;
  - T-10 i T-24 jak w Task 12 na stosie; napisy SRT i TXT z `[usunięto]`;
  - T-04: tylko Głos → obraz bez masek;
  - postęp rośnie w trakcie analizy mowy, a `heartbeat_at` nie starzeje się ponad 60 s;
  - działający worker bez dostępu do internetu (`docker compose` z siecią `internal: true` dla workera w teście) przetwarza zadanie.
- [x] **Krok 3:** README: „Modele mowy” (pobierane przy budowie obrazu, bez tokenów), „Próbka głosu reportera” (przykład `curl` działający w `sh`, `bash` i `zsh`), opis `VELUM_WHISPER_MODEL`, `VELUM_VOICE_METHOD`, `VELUM_VOICE_ACCEPT`, `VELUM_ASR_UNSURE`.
- [x] **Krok 4:** sekcje „Realizacja” i „Do rozważenia później” w tym planie (co najmniej: pamięć renderu przy 3 zadaniach, wagi etapów postępu, wybór mówcy przez redaktora w M6, GPU dla Whispera i kNN-VC, pomiary NF-04, NF-05, NF-13 w M9).
- [x] **Krok 5:** commity: `build(deploy): wbuduj modele mowy w obraz workera`, `docs: opisz modele mowy, próbkę głosu i ustawienia analizy mowy`, `docs: uzupełnij plan M5 o realizację i weryfikację`.

## Realizacja

### Zmiany względem planu

- **Diaryzacja przez sherpa-onnx** (segmentacja pyannote 3.0 w ONNX i wektory WeSpeaker) zamiast pakietu pyannote.audio: bez konta i tokenu przy budowie obrazu. Zapis w `docs/decyzje/0002-modele-mowy.md`.
- **ECAPA ładowane wprost z wag** (`embedding_model.ckpt`, `mean_var_norm_emb.ckpt` przez `load_hyperpyyaml` i domyślne hooki SpeechBrain), bo `from_hparams` zawodzi na Windows (dowiązania symboliczne) i wymaga plików klasyfikatora, których nie pobieramy. Wynik jest bit w bit taki sam jak z `from_hparams`.
- **kNN-VC przetwarza fragment otrzymany z renderu w całości** (render sam dzieli przedziały na ≤ 30 s), a nie dzieli go z zakładką w konwerterze. `torch.hub` dostaje katalog tylko na czas bloku (`torch_hub_dir`), więc ani pobieranie, ani praca nie zmieniają `TORCH_HOME` procesu. Obraz ustawia `TORCH_HOME` tylko dla narzędzi uruchamianych ręcznie.
- **Obraz Docker:** bez sekretu budowania (żaden z modeli nie wymaga tokenu); zamiast niego argument `VELUM_WHISPER_MODEL` (budowa) z tą samą nazwą co ustawienie pracy. `libsndfile1` niepotrzebny (kółko `soundfile` ma bibliotekę w pakiecie).
- **Napisy** (`result.srt`, `result.txt`) leżą na dysku obok wyniku i znikają razem z nim (decyzja kontrolera); zawierają tylko słyszalną w wyniku mowę, wycięte słowa to `[usunięto]`. Jeśli dokumentacja wymaga szyfrowania wyników, poprawka w M7/M8.
- **Wycięcie słowa** jest wydłużane o ogon mowy (`extend_word_ends`, ciągła energia do 500 ms), bo czasy końca słów Whispera bywały krótsze nawet o ok. 0,3 s i końcówka adresu zostawała słyszalna; kompromis: do 500 ms sąsiedniego słowa może zostać uciętych.
- **Testy całościowe** (`test_audio_end_to_end.py`) używają Whispera `small` do wycinania danych (tiny/base mylą polskie adresy i numery) i syntezy bez szumu (`deterministic=True`); Piper jest inaczej niedeterministyczny i wyniki ASR zmieniały się między uruchomieniami.

### Poprawki znalezione w przeglądach zadań

- Task 3: wyjątek z callbacku postępu przerywa diaryzację; puste i bardzo krótkie nagranie nie woła sherpy.
- Task 5 (dane osobowe w mowie): numery dyktowane cyfra po cyfrze, data z dwusłowowym dniem, przycięcie wycięcia do segmentu, „małpa” i „kropka” zamieniane tylko w adresie e-mail.
- Task 8 (render): crossfade wpuszczał oryginał osoby postronnej na granicach przedziału; konwerter był tworzony po całym wideo (błąd modelu kosztował cały render); ogon dźwięku był gubiony przy wideo ze zmianą głosu; brak postępu przy zmianie głosu groził decyzją watchdoga (300 s).
- Task 10: wektor głosu (192) był odszyfrowywany jak wektor twarzy (512) i wywróciłby analizę każdego zadania z takim profilem; AAD rozróżnia teraz szyfrogram twarzy i głosu.
- Task 11: napisy zadania bez mowy nie są zapisywane; plansza napisu najwyżej 6 s; próg diaryzacji czytany z `VELUM_DIARIZATION_THRESHOLD`.
- Task 12 (test całościowy): **angielski adres e-mail podyktowany słowami z kropką przyklejoną do słowa nie był wykrywany** (domena zostawała słyszalna); odmieniona ulica („Ulicę”) i numer domu z kropką („15.”) nie były rozpoznawane (numer zostawał słyszalny); pokrycie e-maila 0,49–0,68 wzrosło do 1,00, a imienia, adresu i telefonu do co najmniej 0,9.
- Task X1: **twarze w zbliżeniu i średnie twarze w niskiej rozdzielczości nie były wykrywane** (defekt M4: `det_size = 1920` powiększał je ponad największe kotwice SCRFD); detektor działa teraz na dwóch rozmiarach (640 i 1920) ze wspólnym NMS, koszt ok. +120 ms na klatkę 1080p. Test WER kNN-VC był niestabilny (losowy głos × szum syntezy × ziarnistość 13 słów); ocenia teraz całą pulę ośmiu głosów, każdy z osobna.

- **Wektor głosu profilu** powstaje przez `VoiceEmbedder.embed_sample`: fragmenty mowy według VAD po 1,5–10 s (najwyżej 20 najdłuższych), tak samo jak wektor mówcy w analizie zadania, a nie z „fragmentów po 3 s” z Task 10. Wektory profilu i zadania są przez to porównywalne.

### Poprawki z przeglądu końcowego M5

- **Mowa osoby postronnej bez słów Whispera nie była zmieniana** (krytyczne, WF-21): fragment bez słów nie dawał segmentu, a render zmienia głos tylko w segmentach. Teraz każdy fragment tury daje segment (także `words = []`), a analiza dopisuje segment bez słów każdej turze, dla której transkrypcja nic nie zwróciła. Segment osoby postronnej bez słów jest zmieniany i **wycinany w całości** (bip albo cisza) jak słowo niezrozumiałe: treść jest nieznana (zasada ostrożności); w napisach to `[usunięto]`, a redaktor przywróci go w M6. Segment reportera bez słów zostaje nietknięty, a `_bounds` zna już tury reportera bez słów (pkt 8 poniżej).
- **Krótka mowa poza turami diaryzacji** (do 1 s) zostawała oryginałem; próg `uncovered` to teraz 200 ms (dwie zakładki VAD po 100 ms przy krawędzi tury).
- **Numery w mowie** były wycinane tylko z poprawną sumą kontrolną: PESEL z jedną źle rozpoznaną cyfrą, „PESEL 850312 04417”, końcówka „17” w „850 312 044 17” i „numer telefonu 604 123 45” zostawały słyszalne. W mowie (nie w tekście z kadru) ciąg grup cyfr o łącznie co najmniej 6 cyfrach jest wycinany bez sumy kontrolnej, a po słowie kluczowym (pesel, telefon, numer, nr, konto, rachunek, dowód, paszport, legitymacja, NIP, REGON i angielskie odpowiedniki; do 3 słów przed ciągiem) już od 3 cyfr, razem z kolejną grupą po jednym wtrąceniu („eee”). Ciąg przed nazwą waluty to kwota i zostaje. Koszt: nadmiar maski (daty zapisane cyframi, duże liczby bez waluty, numery katalogowe).
- **Reguła twarzy przy jednym mówcy była spełniona z definicji** („każdy inny mówca ≤ 0,5 udziału”), więc rozmówca spoza kadru mógł zostać uznany za reportera, gdy w kadrze była twarz reportera. Reguła wymaga teraz co najmniej dwóch mówców z istotnym czasem mowy: każdy co najmniej 3 s i 10% całej mowy (`MIN_SPEAKER_MS`, `MIN_SPEAKER_FRACTION`); inaczej nie rozstrzyga (osoba postronna). Rozpoznanie po próbce głosu działa jak dotąd.
- **API profili ładowało ECAPA (PyTorch) przy każdym `POST /api/reporters`**, także bez próbki głosu, a bez plików modelu kończyło się błędem 500; model powstaje teraz przy pierwszej próbce.
- **Render:** dekodowanie dźwięku bez drugiej kopii (`astype(..., copy=False)`) i ze zwolnieniem listy ramek; wynik konwertera z NaN albo nieskończonością jest zastępowany ciszą w całym kawałku (z ostrzeżeniem w logu), a nie zapisywany.
- **Testy backendu:** `test_mp3_job_accepts_profile_with_voice` wysyłał plik jako administrator i używał ponownie pliku przeniesionego przez pierwsze zadanie (poprawione: operator i dwa pliki); nowy test renderu MP3 z kategorią Głos w workerze (kodek, częstotliwość, kanały, napisy).

### Pomiary (CPU, 16 wątków, modele z `.models/`)

- **Podobieństwo ECAPA** (Piper, ok. 5 s): ten sam głos 0,83–0,87, różne głosy 0,13–0,16. Po kNN-VC oryginał–konwersja 0,14–0,37, konwersja–konwersja innych mówców 0,16–0,34, czyli poniżej `voice_accept` = 0,50. Po całym renderze (Task 12) rozmówcy 0,15–0,43; reporter po renderze 0,94 (T-24), korelacja przebiegu 0,994.
- **McAdams** nie ukrywa mówcy według progu NF-13: podobieństwo do oryginału 0,70 przy α = 0,89 (na syntezie). Domyślny jest więc kNN-VC.
- **Koszt kNN-VC:** 0,53 s zegarowo i 1,85 s czasu procesora na 1 s dźwięku (17 s dźwięku); wczytanie modelu kilka sekund przy pierwszej konwersji.
- **WER** (Whisper tiny, synteza): transkrypcja 0,25 (próg 0,35); po kNN-VC oryginał 0,08, konwersje 0,04–0,27 (najsłabszy głos puli 260: 0,27, wzrost +0,19 przy limicie +0,25).
- **Testy całościowe** (Task 12, CPU): T-23 (MP3) analiza 19 s, render 16 s; T-10 analiza 12–20 s, render 6,5 s; język auto analiza 17 s, render 5 s; T-24 (MP4, 2 kl/s) analiza 93–97 s (przy 5 kl/s 214 s, głównie detekcja sześciu twarzy), render 8 s; T-04 analiza 9 s, render 11 s. Cały moduł ok. 240 s.
- **Detekcja twarzy** (Task X1, klatka 1080p, średnia z 10): 1920 — 1090 ms; 640 + 1920 — 1212 ms (+11%); z wektorami ArcFace 1398 i 1550 ms.
- **Zestawy:** `uv run pytest engine/tests -q` — 340 passed, 2 skipped (557 s); `ruff check` i `ruff format --check` bez błędów.

### Poprawki po uruchomieniu na Dockerze (2026-12-10)

- Napisy zapisywane z końcami linii `\n` niezależnie od systemu (na Windows były `\r\n`); test kodeka MP3 przez `probe`, a nie nazwę dekodera; test próbki głosu szuka w katalogu danych, a nie w całym `%TEMP%`.
- `uv.lock` z kołami sherpa-onnx dla wszystkich platform (budowa obrazu kończyła się błędem); pamięć podręczna `uv` jako `--mount=type=cache`, poza warstwą obrazu (14,6 GB → 11,4 GB).
- **Pamięć workera (poważne).** Zadanie z mową zajmuje 4,3–5,8 GiB, a worker miał na sztywno `--concurrency=3`; przy maszynie wirtualnej Dockera 7,4 GiB jądro zabiło proces workera w trakcie renderu T-24, a potem zawiesiła się cała maszyna. Współbieżność zostaje domyślnie 3 (rozdz. 7.2: do 3 plików równolegle; serwer referencyjny ma 64 GB), ale jest ustawiana przez `VELUM_WORKER_CONCURRENCY`, a kontener workera ma limit pamięci `VELUM_WORKER_MEMORY` (domyślnie `24g`), więc po przekroczeniu jądro zabija proces workera, a nie bazę ani maszynę. README opisuje wymagania pamięci i ustawienia dla 8 GB (1 zadanie, `6g`).
- **Znak życia przy długim braku postępu.** Podczas wczytywania kNN-VC postęp stał na 0,0 nawet ok. 60 s pod obciążeniem i nic nie odświeżało `heartbeat_at`; render został raz uznany za nieaktywny i ponowiony. Ten sam problem dotyczył każdego długiego kroku bez postępu (fragment Whispera lub kNN-VC na obciążonym CPU, dekodowanie i kodowanie dźwięku). `processing.Keepalive` odświeża `heartbeat_at` co 20 s w osobnym wątku i osobnej sesji, tylko dla aktualnej, trwającej próby, i tylko przez `VELUM_JOB_STALE_S` od ostatniego wywołania postępu, więc zabity worker i zawieszona próba są nadal ponawiane. kNN-VC **nie** jest trzymany w pamięci procesu (rozważane w raporcie stanu): dokładałby ok. 1,3 GB na każdy proces workera, a pamięć jest większym problemem niż kilka sekund wczytywania.
- Dokumentacja: licencje Silero VAD i zależności przechodnich M5, `av` w bibliotekach backendu, limit treści profilu (ok. 98 MB), uwaga o przebudowie obrazu po zmianie `VELUM_WHISPER_MODEL`.

### Weryfikacja (2026-12-10)

**Testy:** `uv run pytest backend/tests` (Postgres przez testcontainers) — 455 passed; `uv run pytest engine/tests` — 370 passed, 2 skipped na maszynie z modelami mowy (Windows), 349 passed, 23 skipped bez modeli mowy (macOS); `ruff check`, `ruff format --check` bez błędów; `docker compose config -q` (także z `docker-compose.gpu.yml`) przechodzi.

**Obraz:** 5,49 GB (M4) → 11,4 GB (M5, linux/amd64). Warstwy: zależności 2,67 GB, modele 3,9 GB (Whisper 1,6 GB, punkty kontrolne `torch.hub` 1,3 GB, głosy docelowe kNN-VC 438 MB, InsightFace 326 MB, SpeechBrain 80 MB, sherpa 32 MB), pakiety systemowe 457 MB. Obraz buduje się także na linux/arm64.

**Stos** (osobny projekt Compose `velum-m5check`, porty 8080/8443, własny klucz i wolumeny, usunięty po sprawdzeniu; skrypty `httpx` poza repozytorium):

| Sprawdzenie | Wynik |
|---|---|
| Profil: próbka 20 s → 422, próbka z 42 s mowy → 201, `has_voice` | PASS |
| Próbka głosu w zrzucie bazy i w ok. 44 tys. plików backendu i workera | brak, PASS |
| T-23: MP3 z profilem bez głosu odrzucone; z głosem `gotowe`, wynik MP3 44,1 kHz mono jak wejście | PASS |
| T-10: SRT i TXT z `[usunięto]`, bez imienia, ulicy i cyfr telefonu | PASS |
| T-24: głos reportera bez zmian (korelacja 0,995), głos gościa zmieniony, twarze zamaskowane | PASS |
| T-04: MP4 1280×720, tylko Głos → 0 ścieżek obrazu, 6 segmentów, żaden reportera; podobieństwo ECAPA wyniku do oryginału 0,25, 0,36 i 0,13 (< 0,50); strumienie H.264 1280×720 60 klatek i AAC 48 kHz mono jak wejście; napisy z etykietami „Mówca 1”, „Mówca 2” | PASS |
| Worker bez internetu (sieć `internal: true`, `urlopen` do Hugging Face kończy się `URLError`): T-04 przetworzone, modele (Whisper, sherpa, ECAPA, kNN-VC z `torch.hub`) czytane z obrazu jako użytkownik `velum` | PASS |
| Postęp rośnie w trakcie analizy mowy | PASS |
| `heartbeat_at` ≤ 60 s: przed poprawką najwięcej 59,7 s; po poprawce najwięcej 18,1 s (świeży worker, render z wczytywaniem kNN-VC przy postępie 0) | PASS |
| `VELUM_WORKER_CONCURRENCY=1`, `VELUM_WORKER_MEMORY=6g`: szczyt workera 4,6 GiB (T-04) | PASS |
| libsndfile w obrazie | 1.2.2, PASS |
| Trzy zadania z mową naraz | NIE SPRAWDZONE: maszyny zespołu mają 8 GB dla Dockera; do pomiaru na serwerze referencyjnym (pkt 1 poniżej) |

Czasy na CPU, jedno zadanie naraz (T-23, T-10 i T-24 na Windows, 16 wątków; T-04 na macOS arm64, 12 rdzeni, maszyna wirtualna 8 GB):

| Zadanie | Analiza | Render | Szczyt pamięci workera |
|---|---|---|---|
| T-23 (MP3) | 181 s | 37 s | 4,3 GiB |
| T-10 | 127 s | 44 s | 5,1 GiB |
| T-24 (MP4, twarze i mowa) | 331 s | 68 s | 5,8 GiB |
| T-04 (MP4 30 s, tylko Głos) | 52 s | 31–38 s | 4,6 GiB |

## Do rozważenia później

1. **Pamięć przy trzech zadaniach (do zmierzenia na serwerze referencyjnym).** Render dekoduje cały dźwięk do pamięci (30 min stereo 48 kHz `float32` ≈ 690 MB, szczyt `decode_audio` ok. 3 razy tyle), a każdy z trzech procesów workera ładuje własne modele (Whisper, WavLM-Large, ECAPA). Zmierzyć szczyt pamięci przy trzech zadaniach naraz i ewentualnie przetwarzać dźwięk strumieniowo albo ograniczyć współbieżność renderu.
2. **Wagi etapów postępu (M3 pkt 3).** `_Phases` dzieli postęp po równo między obraz i mowę, a analiza mowy na CPU (Whisper, diaryzacja) trwa wielokrotnie dłużej od analizy obrazu z krokiem 5; pasek postępu i szacowany czas są przez to nierówne. Do zmierzenia na materiale 30 min i ustawienia wag.
3. **Wybór mówcy przez redaktora (M6).** Reporter widoczny w kadrze z drugą osobą nie jest rozstrzygany regułą twarzy i jest traktowany jak osoba postronna (głos zmieniony); redaktor powinien móc wskazać mówcę i przywrócić niezrozumiałe fragmenty (`niezrozumiale`), oraz zobaczyć ostrzeżenie w konfiguracji zadania.
4. **GPU dla Whispera i kNN-VC.** Obraz ma PyTorch w wersji CPU i `faster-whisper` na CPU; `docker-compose.gpu.yml` nie przyspiesza mowy. kNN-VC kosztuje 0,53 s zegarowo na 1 s dźwięku, więc 30 min rozmowy to ok. 16 min samego renderu. Wariant obrazu z CUDA (`torch`, `ctranslate2`) i pomiar na serwerze referencyjnym.
5. **Pomiary na prawdziwym materiale (M9):** NF-04 (czas przetwarzania względem długości nagrania, w tym trzy zadania naraz), NF-05 (skuteczność wycinania danych osobowych w mowie, dotąd synteza Piper i krótkie nagrania), NF-13 (zasłonięcie mówcy: ECAPA ≥ `voice_accept` 0,50 do potwierdzenia na zbiorze klienta; WER po kNN-VC na prawdziwych głosach przy marginesie 0,04 w teście; McAdams nie spełnia progu na syntezie).
6. **Wydajność kNN-VC:** model ładowany przy każdym renderze (kilka sekund) zamiast raz na proces; cisza do 25 ms na końcu każdego fragmentu 30 s i możliwe kliknięcia na złączach fragmentów (brak zakładki). Do poprawy razem z pomiarami (pkt 5).
7. **Pula głosów docelowych.** Głos 260 jest najsłabszy pod względem zrozumiałości (WER +0,19), a 6930 drugi (+0,15); kandydaci do przycięcia puli lub wymiany po pomiarze na prawdziwych nagraniach.
8. **Wycięcie słów.** `extend_word_ends` ignoruje początek następnego słowa i może uciąć do 500 ms sąsiedniego; `_bounds` ma złożoność O(n²) przy bardzo długich transkrypcjach; napisy mają wydłużony `end_ms`.
9. **Dane osobowe w mowie, luki (NF-05):** dwucyfrowe lata urodzenia nie są wykrywane; każdy ciąg co najmniej 6 cyfr w mowie jest wycinany bez sumy kontrolnej (nadmiar maski: daty cyframi, duże liczby bez waluty, numery katalogowe; lista walut i słów kluczowych do dopracowania na prawdziwych nagraniach); „dowód ABC123456” bez wykrycia (prawdopodobnie suma kontrolna, do sprawdzenia); transkrypcja Whispera `tiny` skleja „Jan Kowalski” w jedno słowo, więc produkcyjny model i jakość podziału słów trzeba sprawdzić na prawdziwych nagraniach.
10. **Duże twarze.** Detektor nie ma przebiegu dla twarzy większych niż cały kadr (InsightFace używa domyślnie także 128; koszt znikomy, brak przypadku testowego).
11. **Napisy jako jawny plik na dysku.** `ResultFile` nie podlega retencji, więc transkrypcja wypowiedzi osób postronnych (bez danych osobowych) zostaje do usunięcia wyniku; jeśli dokumentacja wymaga szyfrowania wyników, zaszyfrować albo generować napisy z segmentów na żądanie (ale segmenty znikają po retencji). Do M7/M8 i UI: `JobOut` nie informuje o dostępności napisów.
12. **Licencje (NF-23, M9):** WeSpeaker ResNet34 (wektory sherpa-onnx) i głosy Piper (tylko testy) wymagają potwierdzenia; kNN-VC (MIT) i LibriSpeech (CC BY 4.0) wymagają wzmianki o autorach w dokumentacji; Piper TTS (GPL) jest tylko w zależnościach deweloperskich i nie trafia do obrazu.
13. **Drobne:** w `.env.example` jest już `VELUM_DIARIZATION_THRESHOLD` (teraz czytany); `torch_hub_dir` używa prywatnego `torch.hub._hub_dir`; `mean_var_norm_emb` jest ładowane, choć `embed` go nie używa; fabryki analizatora typowane jako `object` zamiast `Protocol`; ogólny komunikat błędu przy braku modeli mowy w obrazie; łączenie fragmentów 30 s bez przejścia.
14. **Wykrywanie aktywnego mówcy (M6).** Reguła twarzy nie wie, kto w kadrze mówi; przy jednym mówcy w diaryzacji albo drugim mówcy krótszym niż 3 s lub 10% mowy nie rozstrzyga i reporter bez próbki głosu ma zmieniony głos. Wykrywanie ruchu ust (active speaker detection) albo wybór mówcy przez redaktora w M6 rozstrzygną te przypadki; progi 3 s i 10% do sprawdzenia na prawdziwych nagraniach (M9).
15. **Segmenty osób postronnych bez słów** są wycinane w całości (bip na całej wypowiedzi, także na szumie lub muzyce wziętych przez diaryzację za mowę). M6 potrzebuje sposobu, by redaktor przywrócił taki segment (segment nie ma słowa, które można odznaczyć).
16. **WF-19 w wideo bez kategorii Twarze.** Analiza obrazu działa tylko przy kategorii Twarze lub Tekst, a twarze są wykrywane tylko przy kategorii Twarze. W zadaniu wideo z kategorią Głos bez Twarzy reportera z profilem bez próbki głosu nie da się więc rozpoznać i jego głos jest zmieniany (bez komunikatu; błąd po bezpiecznej stronie). Do decyzji: odrzucać takie połączenie jak dla MP3, wykrywać twarze na potrzeby rozpoznania reportera bez masek albo ostrzegać w konfiguracji zadania (M6).
17. **Drobne z przeglądu końcowego:** `_reporters` ładuje ECAPA i liczy wektory mówców także wtedy, gdy żaden wybrany profil nie ma próbki głosu (zbędna pamięć i czas); `reporters.set_voice` nie sprawdza kształtu wektora (192); próbka głosu w surowym AAC (ADTS) jest odrzucana, choć plan wymienia „M4A/AAC” (komunikat mówi „WAV, MP3, M4A”); przykłady `curl` w README nie pokazują, jak uzyskać `cookies.txt` (logowanie z 2FA).
