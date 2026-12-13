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

Plik `secrets/master.key` zawiera klucz główny (32 losowe bajty w base64). Kontenery `backend`, `worker` i `maintenance` dostają go jako Docker secret (`/run/secrets/velum_master_key`); nie trafia on do bazy ani na wolumen danych. Wyprowadzane są z niego klucze szyfrujące sekrety 2FA w bazie oraz klucze poszczególnych zadań w sejfie.

- **Utrata klucza oznacza utratę wszystkich oryginałów w sejfie i sekretów 2FA.** Zrób kopię zapasową pliku i przechowuj ją oddzielnie od danych.
- Nie zmieniaj klucza po pierwszym uruchomieniu: zaszyfrowanych nim danych nie da się potem odczytać.
- Na produkcji plik powinien leżeć na innym nośniku niż dane (NF-10). Uprawnienia muszą pozwalać na odczyt użytkownikowi `velum` (uid 1000) w kontenerze.
- Katalog `secrets/` jest w `.gitignore`; nigdy nie commituj klucza.

### Sejf i retencja

Oryginały i dane pośrednie zadań są zapisywane na wolumenie `velum-data` wyłącznie w postaci zaszyfrowanej (AES-256-GCM, osobny klucz dla każdego zadania). Usługa `scheduler` (Celery beat) co 30 s zleca workerowi `maintenance` usuwanie danych, których retencja minęła, oraz wygaszanie zadań czekających na przegląd dłużej niż 7 dni. Usunięcie polega na zniszczeniu klucza zadania (crypto-shredding), a potem plików; każde trafia do dziennika audytu. Domyślną i maksymalną retencję (od 5 s do 7 dni) ustawia administrator.

### Przetwarzanie zadań

Zadania Celery trafiają do dwóch kolejek obsługiwanych przez osobne kontenery:

- `processing` (usługa `worker`, domyślnie najwyżej 3 zadania naraz): analiza materiału i render wyniku;
- `maintenance` (usługa `maintenance`): retencja co 30 s i watchdog co 60 s.

**Pamięć.** Każdy proces workera ładuje własne modele (obraz, Whisper, diaryzacja, ECAPA, kNN-VC). Zadanie z mową zajmuje do ok. 6 GB pamięci (zmierzone na CPU: 4,3–5,8 GB), więc trzy zadania naraz potrzebują ok. 18 GB dla samego workera; serwer referencyjny ma 64 GB. Liczbę zadań naraz ustawia `VELUM_WORKER_CONCURRENCY` (domyślnie 3), a limit pamięci kontenera `VELUM_WORKER_MEMORY` (domyślnie `24g`). Po przekroczeniu limitu jądro zabija proces workera, a nie bazę ani całą maszynę wirtualną Dockera, i zadanie wraca do kolejki. Na komputerze z 8 GB dla Dockera (np. Docker Desktop) ustaw w `.env` `VELUM_WORKER_CONCURRENCY=1` i `VELUM_WORKER_MEMORY=6g`; przy trzech zadaniach na takiej maszynie jądro zabijało workera, a później zawieszała się cała maszyna wirtualna.

Worker zapisuje postęp, przewidywany czas do końca i znak życia (`heartbeat_at`) najwyżej co 2 s. Gdy postęp długo stoi (ładowanie modeli mowy, długi fragment transkrypcji lub zmiany głosu na obciążonym procesorze), osobny wątek odświeża znak życia co 20 s, ale tylko przez `VELUM_JOB_STALE_S` od ostatniego zgłoszenia postępu, więc zawieszone zadanie nadal zostanie ponowione. Gdy znak życia zadania w stanie `analiza` lub `eksport` jest starszy niż `VELUM_JOB_STALE_S` (domyślnie 300 s), na przykład po zabiciu workera, watchdog zleca je ponownie. Analiza i render mają osobny limit trzech prób; gdy trzecia próba etapu też zostanie przerwana, zadanie przechodzi w stan `blad`. Błąd samego materiału (np. uszkodzony plik) daje `blad` od razu, bez ponawiania. Każde zlecenie ma numer próby, więc spóźniona wiadomość ze starej próby niczego nie nadpisuje.

Zadanie czekające w kolejce (`w_kolejce` albo `zatwierdzone`) dłużej niż `VELUM_JOB_REQUEUE_S` (domyślnie 3600 s) dostaje to samo zlecenie jeszcze raz, na wypadek gdyby wiadomość zaginęła w drodze do Redis. Duplikat jest pomijany, więc przy długiej kolejce nic złego się nie dzieje.

Render uruchamia wyłącznie zatwierdzenie przez redaktora. Każda próba renderu pisze do własnego katalogu `results/<id zadania>/<numer próby>/` na wolumenie `velum-data`, więc przerwana albo spóźniona próba nie uszkodzi wyniku próby aktualnej.

### Wgrywanie materiału przez API

Plik (MP4, MOV, MP3, do 30 min, obraz od 1280×720 do 3840×2160 o parzystych wymiarach, także pionowy) jest wysyłany porcjami i szyfrowany zaraz po odebraniu każdej porcji:

1. `POST /api/uploads` z `{"filename": "...", "size": <bajty>}` zwraca `id` i `chunk_bytes` (8 MiB).
2. `PUT /api/uploads/{id}` z nagłówkiem `Upload-Offset: <przesunięcie>` i treścią porcji. Każda porcja oprócz ostatniej musi mieć długość będącą wielokrotnością 1 MiB i nie większą niż `chunk_bytes`.
3. Po przerwaniu połączenia `GET /api/uploads/{id}` podaje `received`, czyli od którego bajtu wznowić.
4. `POST /api/uploads/{id}/complete` sprawdza format, kodeki, rozdzielczość i długość. Plik niezgodny ze specyfikacją jest od razu usuwany, a odpowiedź 422 podaje przyczynę.
5. `POST /api/jobs` z `{"upload_ids": [...], "categories": [...], ...}` tworzy zadania (do 10 plików w partii; każdy plik dostaje osobny wynik lub błąd).

Stan zadania pokazuje `GET /api/jobs/{id}`. Redaktor zatwierdza je przez `POST /api/jobs/{id}/approve` albo odrzuca przez `POST /api/jobs/{id}/reject`. Gotowy wynik pobiera się przez `GET /api/jobs/{id}/result` (nazwa `<nazwa>_anon_<RRRRMMDD>.<rozszerzenie>`), a usuwa przez `DELETE /api/jobs/{id}/result`.

Użytkownik może mieć najwyżej 20 wysyłek, z których nie powstało jeszcze zadanie (także już sprawdzonych). Wysyłka bez aktywności przez 24 godziny jest usuwana. Wysyłkę można też usunąć wcześniej przez `DELETE /api/uploads/{id}`. Usunięcie wysyłki, odrzucenie pliku, utworzenie i każda zmiana stanu zadania oraz pobranie i usunięcie wyniku trafiają do dziennika audytu (bez nazwy pliku).

### Modele i licencje

Analiza obrazu korzysta wyłącznie z gotowych, wytrenowanych modeli: wykrywanie i rozpoznawanie twarzy (InsightFace `buffalo_l`), tablice rejestracyjne (open-image-models, YOLOv9), tekst (RapidOCR) i dane osobowe w tekście (reguły oraz spaCy `pl_core_news_sm` i `en_core_web_sm`). Licencje modeli i bibliotek opisuje [docs/licencje.md](docs/licencje.md); `buffalo_l` jest dostępny tylko do użytku niekomercyjnego.

Modele twarzy i tablic są pobierane przy budowie obrazu do `/opt/velum/models` (`VELUM_MODELS_DIR`), więc działający system nie łączy się z internetem. Modele OCR i spaCy są częścią zainstalowanych pakietów. Do pracy lokalnej modele pobiera polecenie:

```bash
uv run python -m velum_engine.models fetch .models
```

Ustawienia analizy (zmienne w `.env`, przekazywane do backendu i workera):

- `VELUM_DEVICE` (domyślnie `cpu`): `cuda` włącza GPU, o ile onnxruntime je oferuje; w przeciwnym razie analiza idzie na CPU, a w dzienniku pojawia się ostrzeżenie;
- `VELUM_VISION_STRIDE` (domyślnie 1): analiza co N-tej klatki, a maski w klatkach pomiędzy są interpolowane. Większa wartość przyspiesza analizę na CPU kosztem dokładności przy szybkim ruchu;
- `VELUM_REPORTER_ACCEPT` i `VELUM_REPORTER_REVIEW` (domyślnie 0,45 i 0,30): progi podobieństwa twarzy do profilu reportera. Twarz powyżej pierwszego progu zostaje odsłonięta, a twarz pomiędzy progami jest zamaskowana i oznaczona do przejrzenia.
- `VELUM_WHISPER_MODEL` (domyślnie `large-v3-turbo`): model rozpoznawania mowy (faster-whisper);
- `VELUM_DIARIZATION_THRESHOLD` (domyślnie 0,5): próg grupowania fragmentów mowy w mówców przy diaryzacji;
- `VELUM_VOICE_METHOD` (domyślnie `knnvc`): zmiana głosu osób postronnych, `knnvc` albo lżejsza na CPU `mcadams`; inna wartość zatrzymuje start z błędem konfiguracji;
- `VELUM_VOICE_ACCEPT` (domyślnie 0,50): próg podobieństwa głosu do próbki z profilu reportera;
- `VELUM_ASR_UNSURE` (domyślnie 0,30): słowo osoby postronnej rozpoznane z mniejszą pewnością jest wycinane jako niezrozumiałe.

### Modele mowy

Analiza mowy też korzysta wyłącznie z gotowych modeli, pobieranych przy budowie obrazu do `/opt/velum/models` (bez kont i tokenów, z publicznych adresów):

- Whisper (faster-whisper, domyślnie `large-v3-turbo`, nazwa z `VELUM_WHISPER_MODEL`) rozpoznaje mowę i jej język;
- segmentacja pyannote 3.0 i wektory mówców WeSpeaker (sherpa-onnx) dzielą nagranie na mówców;
- ECAPA (SpeechBrain) daje wektory głosu do rozpoznania reportera;
- kNN-VC (WavLM-Large, HiFi-GAN, `torch.hub` w `/opt/velum/models/torch`) zmienia głos osób postronnych; cechy ośmiu głosów docelowych (LibriSpeech test-clean, CC BY 4.0) są liczone przy pobraniu, a nagrania nie zostają w obrazie.

Obraz ustawia `HF_HUB_OFFLINE=1` i `TORCH_HOME`, więc działający system czyta modele tylko z dysku. Pierwsza budowa pobiera kilka GB (m.in. WavLM-Large ok. 1,2 GB i Whisper), a zmiana kodu aplikacji nie pobiera ich ponownie. Inny model Whispera wbudowuje się zmienną `VELUM_WHISPER_MODEL` w `.env` przed `docker compose build`; ta sama zmienna wybiera model w czasie pracy, więc budowa i uruchomienie muszą mieć ją taką samą. Praca lokalna: `uv run python -m velum_engine.models fetch .models` pobiera modele obrazu i mowy (opcja `--whisper tiny` dla szybszych testów).

### Próbka głosu reportera

Rozpoznanie reportera po głosie wymaga próbki: WAV, MP3 albo M4A, najwyżej 20 MB i 10 min, w której jest co najmniej 30 s mowy (według detekcji mowy). Próbka nie jest zapisywana; system przechowuje tylko zaszyfrowany wektor głosu. Dodaje się ją w polu `voice` (base64) przy zakładaniu profilu albo później przez `PUT /api/reporters/{id}/voice`. Plik MP3 można powiązać tylko z profilem, który ma próbkę głosu. Przykład (polecenia działają w `sh`, `bash` i `zsh`; `base64 < plik | tr -d '\n'` daje jedną linię na Linuksie i macOS):

```bash
{
  printf '{"voice": "'
  base64 < glos.wav | tr -d '\n'
  printf '"}'
} > body.json
curl -k -b cookies.txt -X PUT -H "Origin: https://localhost" -H "Content-Type: application/json" \
  --data-binary @body.json https://localhost/api/reporters/<id profilu>/voice
rm body.json
```

Odpowiedź zawiera `"has_voice": true`. Próbka krótsza niż 30 s mowy daje 422. Przy zakładaniu profilu to samo pole `voice` dodaje się obok `photos` w treści z sekcji „Profile reporterów” poniżej. Napisy i transkrypcję gotowego wyniku (z `[usunięto]` w miejscu wyciętych słów) pobiera `GET /api/jobs/{id}/result/subtitles?format=srt` albo `format=txt`.

### Profile reporterów

Administrator zakłada profil z 3–10 zdjęć twarzy (JPEG lub PNG, do 5 MB każde, na każdym dokładnie jedna twarz). Zdjęcia nie są zapisywane: system przechowuje tylko zaszyfrowany wektor cech twarzy. Profil zakłada się przez `POST /api/reporters` w zalogowanej sesji administratora. Zdjęcia w base64 są za duże, żeby podać je w wierszu poleceń, więc treść żądania trafia najpierw do pliku (polecenia działają w `sh`, `bash` i `zsh`, na Linuksie i macOS):

```bash
{
  printf '{"name": "Jan Kowalski", "photos": ['
  sep=
  for f in a.jpg b.jpg c.jpg; do
    printf '%s"' "$sep"; base64 < "$f" | tr -d '\n'; printf '"'; sep=,
  done
  printf ']}'
} > body.json
curl -k -b cookies.txt -H "Origin: https://localhost" -H "Content-Type: application/json" \
  --data-binary @body.json https://localhost/api/reporters
rm body.json
```

Treść żądania może mieć najwyżej ok. 98 MB (10 zdjęć po 5 MB i próbka głosu do 20 MB, wszystko w base64). Backend wczytuje ją dopiero po sprawdzeniu sesji i roli administratora.

Lista profili to `GET /api/reporters`, a usunięcie `DELETE /api/reporters/{id}`. Identyfikatory profili podaje się przy tworzeniu zadania w polu `reporter_ids`; twarz reportera nie jest wtedy maskowana. Plik MP3 można powiązać tylko z profilem, który ma próbkę głosu (zob. „Próbka głosu reportera”).

### Interfejs

Interfejs działa pod https://localhost (Chrome, Edge, Firefox; ekran od 1366 px szerokości). Jest w całości po polsku i spełnia WCAG 2.1 AA: każdą czynność da się wykonać klawiaturą.

- **Pierwsze logowanie:** login i hasło tymczasowe (od administratora albo z `app.cli create-admin`), potem zmiana hasła (12–128 znaków) i konfiguracja 2FA: kod QR albo klucz do przepisania w aplikacji uwierzytelniającej. Kolejne logowania: hasło i kod jednorazowy.
- **Operator:** „Nowe zadanie” (pliki MP4, MOV, MP3 wysyłane porcjami z możliwością wznowienia, kategorie, reporterzy, retencja) i lista zadań z postępem. O końcu przetwarzania informuje komunikat na każdej stronie.
- **Redaktor:** „Przejrzyj” na liście zadań otwiera widok przeglądu: odtwarzacz z przełącznikiem „Oryginał / Wynik” (klawisze `O` / `W`, spacja, strzałki o klatkę, z `Shift` o sekundę), oś czasu masek, lista obiektów z przełącznikami masek i zakresem czasu, ręczna maska, transkrypcja ze słowami do wycięcia albo przywrócenia oraz „Odrzuć” i „Zatwierdź i eksportuj”. Przy mówcy w transkrypcji widać rozpoznany język segmentu. Wynik pobiera się z listy zadań, a przy zadaniach z mową także napisy SRT i transkrypcję TXT.
- **Administrator:** konta (hasło tymczasowe pokazywane raz), retencja, profile reporterów (zdjęcia i opcjonalna próbka głosu, którą można też dodać albo wymienić później), dziennik audytu.
- **IOD:** tylko dziennik audytu.

### Podglądy przeglądu

Analiza tworzy podgląd oryginału, a każda seria korekt redaktora (po 3 s bez kolejnych zmian) odświeża podgląd wyniku. Podglądy mają najwyżej 1280 px dłuższego boku (H.264 i AAC), leżą w sejfie zaszyfrowane jak oryginał, podlegają tej samej retencji i nie trafiają do pamięci podręcznej przeglądarki. Dopóki podgląd wyniku się odświeża, odtwarzacz dorysowuje maski na oryginale. Dźwięk podglądu wyniku powstaje tak jak w renderze: bip albo cisza na wyciętych słowach i zmiana głosu osób postronnych tą samą metodą (`VELUM_VOICE_METHOD`), więc przy kNN-VC na CPU odświeżenie podglądu z mową osób postronnych trwa dłużej. Uzasadnienie: `docs/decyzje/0004-podglad-przegladu.md`.

Ręczną maskę worker śledzi od wskazanej klatki do przodu (VitTrack, `docs/decyzje/0005-sledzenie-recznej-maski.md`). Zadania nie da się zatwierdzić, dopóki śledzenie trwa.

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
npm run e2e                   # testy całego procesu na działającym stosie (frontend/e2e/README.md)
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
| `docs/decyzje/` | zapisy decyzji projektowych i odstępstw od specyfikacji |

## Zasady pracy

- Nie commitujemy bezpośrednio na `main`. Każda zmiana powstaje na gałęzi (`feat/…`, `fix/…`, `docs/…`) i trafia do `main` przez pull request.
- Commity są małe, po jednej logicznej zmianie, w formacie [Conventional Commits](https://www.conventionalcommits.org/): `feat(backend): …`, `fix: …`, `test: …`, `docs: …`, `build: …`, `ci: …`.
- Przed pushem: `uv run ruff check .`, `uv run ruff format --check .`, `uv run pytest` oraz `npm run lint && npm test` w `frontend/`. To samo sprawdza CI.
- Modele AI pochodzą z gotowych, wytrenowanych pakietów; nie trenujemy własnych modeli.
