# M6: interfejs — plan implementacji

> **Dla agentów:** wymagany sub-skill: superpowers:subagent-driven-development (zalecany) lub superpowers:executing-plans. Kroki używają checkboxów (`- [ ]`) do śledzenia postępu.

**Cel:** użytkownicy obsługują cały proces w przeglądarce, po polsku i zgodnie z WCAG 2.1 AA:
- logowanie z 2FA i pierwsze logowanie;
- nowe zadanie: partia plików wysyłana porcjami z możliwością wznowienia i konfiguracja;
- lista zadań z postępem i powiadomieniem o zakończeniu;
- widok przeglądu z odtwarzaczem oryginał / wynik, osią czasu, listą obiektów i transkrypcją;
- korekty redaktora: wyłączenie maski, ręczna maska śledzona przez system, zmiana zakresu czasu, przywrócenie lub wycięcie słowa;
- zatwierdzenie i odrzucenie;
- panel administratora: konta, retencja, profile reporterów i dziennik audytu (także dla IOD).

**Architektura:**
- **Backend dostaje API przeglądu i korekt** (`backend/app/api/review.py`):
  - odczyt ścieżek, ramek i transkrypcji;
  - korekty tylko w stanie `do_przegladu` i tylko przez Redaktora;
  - podgląd wideo z sejfu z obsługą `Range`.
- **Podgląd wyniku jest prawdziwym renderem** (decyzja zespołu z 2026-12-09).
  - Worker tworzy dwa pliki podglądu: oryginał i wynik z maskami, w formacie odtwarzanym przez każdą przeglądarkę z NF-18 (MP4, H.264 do 720p, AAC).
  - Oba są szyfrowane kluczem zadania jak każde dane pośrednie.
  - Podgląd wyniku jest renderowany ponownie po każdej serii korekt.
  - Do czasu odświeżenia odtwarzacz rysuje aktualne maski jako nakładkę na podgląd oryginału, więc korekta jest widoczna od razu (NF-09).
- **Ręczna maska jest śledzona przez worker** (decyzja zespołu z 2026-12-09) gotowym trackerem VitTrack z OpenCV (model z `opencv_zoo`, Apache-2.0). Śledzenie trwa do zgubienia obiektu albo do wskazanej klatki końcowej.
- **Frontend:**
  - React 19 + TypeScript + Vite i prymitywy Radix UI (rozdz. 14);
  - React Router do nawigacji, TanStack Query do danych i odpytywania;
  - MSW do atrap API w testach, `vitest-axe` do audytu dostępności każdego widoku;
  - Playwright z `@axe-core/playwright` do testu całego procesu klawiaturą na działającym stosie.

**Tech stack:** React, TypeScript, Vite, Radix UI, React Router, TanStack Query, `qrcode` (kod QR dla TOTP, generowany lokalnie), Fontsource (fonty z paczki, bez CDN), Vitest, Testing Library, MSW, vitest-axe, Playwright; po stronie serwera FastAPI, SQLAlchemy + Alembic, PyAV, OpenCV (`TrackerVit`), Celery.

**Specyfikacja:** dokumentacja wymagań zespołu w najnowszej wersji (`z2_DIW.docx`, poza repo; numeracja WF/T taka jak w planach).
- **Wymagania:**
  - główne: WF-24 (widok przeglądu), WF-25 (korekty), WF-27 (odrzucenie), WF-42 (profile reporterów w interfejsie), NF-09, NF-16, NF-17, NF-18;
  - interfejs dla wymagań z wcześniejszych etapów: WF-01, WF-03, WF-04, WF-05–WF-11, WF-23, WF-39, WF-43.
- **Rozdziały:** 7.1 (`Track`, `SpeechSegment`), 7.2 (przejścia stanów, retencja liczona od zatwierdzenia), 8.2 (szkic ekranów A i B, Rys. 1), 14 (Radix UI, „odtwarzacz wideo z nakładką masek”).
- **Testy akceptacyjne:**
  - T-12 (wyłączenie maski i ręczna maska na identyfikatorze; eksport dopiero po zatwierdzeniu);
  - T-20 (audyt axe i cały proces klawiaturą, interfejs po polsku);
  - T-25 (widok przeglądu po analizie);
  - T-28 (profil reportera z 2, a potem z 3 zdjęciami; część głosowa po scaleniu M5).
- **Wcześniejsze dokumenty:** roadmapa i sekcje „Do rozważenia później” planów M3 i M4:
  - M3 pkt 6: odtwarzacz nie może używać `GET /result`, bo każde żądanie `Range` dopisuje wpis do audytu. Podgląd ma osobny punkt dostępu, a audyt rejestruje otwarcie przeglądu.
  - M3 pkt 7: ponowienie zadania po błędzie zostaje na później (sekcja „Poza zakresem”).
  - M4 pkt 6: nadmiarowe maski tekstu redaktor wyłącza w przeglądzie.

## Decyzje zakresu i odstępstwa od specyfikacji

- **Dwa pliki podglądu zamiast odtwarzania oryginału.**
  - Oryginał bywa w H.265 albo w MOV, których Firefox nie odtwarza (NF-18), a pełna rozdzielczość 4K jest za ciężka do przeglądania w sieci.
  - Podgląd ma najwyżej 1280 px dłuższego boku, H.264 (`libx264`, `preset=veryfast`, `crf=26`), AAC 128 kb/s i atom `moov` na końcu pliku. Przeglądarki dociągają `moov` zapytaniem `Range`, więc `faststart` (drugi przebieg po pliku) nie jest potrzebny.
  - Numery klatek i znaczniki czasu podglądu są takie same jak w oryginale (ta sama podstawa czasu, bez gubienia klatek), więc ramki ścieżek pasują do obu plików po przeskalowaniu.
- **Podgląd wyniku zawiera maski obrazu i zmiany dźwięku.**
  - Maski nakłada ta sama funkcja co render wyniku (`pipeline._masked`).
  - Dźwięk przechodzi przez protokół `AudioRedactor`. M6 daje implementację, która tylko przekodowuje, a M5 podłączy wycinanie słów i zmianę głosu (sekcja „Integracja z M5”).
  - Do tego czasu interfejs wyświetla informację, że podgląd nie zawiera jeszcze zmian dźwięku.
- **Odświeżanie podglądu wyniku.**
  - Każda korekta zwiększa `preview_version` zadania i zleca render podglądu z opóźnieniem 3 s (`countdown`), więc seria szybkich korekt daje jeden render.
  - Worker renderuje najnowszą wersję. Wynik starszej wersji odrzuca, jeśli w trakcie przyszła nowa.
  - Odtwarzacz pokazuje „Podgląd wyniku jest nieaktualny, odświeżanie…”, a do tego czasu rysuje maski nakładką.
- **Podgląd oryginału powstaje razem z analizą**, w tym samym przebiegu dekodowania (pipeline dostaje opcjonalnego odbiorcę klatek), żeby nie dekodować materiału dwa razy. Podgląd wyniku jest osobnym zleceniem po analizie.
- **Zapis podglądu wprost do sejfu.**
  - Muxer MP4 pisze sekwencyjnie i wraca tylko do nagłówka atomu `mdat`, żeby wpisać jego rozmiar.
  - `SealedWriter` trzyma w pamięci tylko pierwszą porcję (1 MiB), pozostałe szyfruje od razu i zapisuje pierwszą porcję przy zamknięciu.
  - Każdy inny powrót muxera to błąd. Niezaszyfrowany podgląd nigdy nie trafia na dysk (rozdz. 7.2).
- **Ręczna maska (WF-25).**
  - Redaktor rysuje prostokąt na zatrzymanej klatce.
  - Worker śledzi go od tej klatki do przodu trackerem `TrackerVit` do wskazanej klatki końcowej, końca materiału albo zgubienia obiektu (wynik trackera poniżej 0,3 przez 0,5 s).
  - W klatkach z niepewnym wynikiem maska zostaje w ostatnim pewnym położeniu (zasada ostrożności).
  - Ścieżka ma kategorię `recznie` i źródło `redaktor`. Do końca śledzenia ma stan `w_toku` i maskuje już klatkę początkową.
  - Śledzenie do tyłu nie jest potrzebne: redaktor rysuje maskę w pierwszej klatce, w której obiekt jest widoczny.
- **Zmiana zakresu czasu maski (WF-25).**
  - Skrócenie usuwa ramki spoza zakresu.
  - Wydłużenie ścieżki automatycznej albo ręcznej zleca śledzenie od skrajnej ramki do nowej granicy: do przodu od ostatniej, do tyłu od pierwszej (tracker na klatkach w odwrotnej kolejności).
  - Gdy tracker zgubi obiekt, maska zostaje w ostatnim pewnym położeniu do nowej granicy, bo redaktor wprost zażądał zakrycia tego zakresu.
- **Korekta słowa (WF-25):**
  - zmienia `Word.redacted` w zaszyfrowanej transkrypcji;
  - `is_pii` zostaje bez zmian, żeby było widać, co wykrył system, a co zmienił redaktor;
  - nowe pole `Word.edited` (domyślnie `False`) zaznacza słowo zmienione ręcznie;
  - render dźwięku (M5) wycina słowa z `redacted = True`.
- **Uprawnienia.**
  - Odczyt przeglądu: Redaktor (wszystkie zadania) i Operator (tylko własne, tak jak `GET /api/jobs/{id}`).
  - Korekty, zatwierdzenie i odrzucenie: tylko Redaktor (WF-02, T-02).
  - Administrator i IOD nie widzą materiałów: przegląd zawiera dane osobowe, a WF-43 daje im tylko dziennik audytu.
- **Audyt (WF-43).**
  - `job.review_opened` przy pierwszym odczycie przeglądu w danej sesji (znacznik w Redis na czas sesji), bez wpisu przy każdym zapytaniu `Range`.
  - `job.corrected` przy każdej korekcie, w `details` rodzaj korekty i kategoria, bez treści słów.
  - Liczba korekt w `jobs.corrections`, potrzebna do statystyk w M7 (WF-40).
- **Dziennik audytu pokazuje login**, bo IOD nie ma dostępu do listy kont: `AuditEntry` dostaje pole `user_login`.
- **Powiadomienie o zakończeniu (WF-11)** działa przez odpytywanie co 3 s, dopóki na liście są zadania w toku. Przejście do `do_przegladu`, `gotowe` albo `blad` pokazuje komunikat (Radix Toast) i ogłasza go czytnikom ekranu przez region `aria-live="polite"`.
- **Wygasanie sesji (WF-04).** Odpowiedź 401 na dowolne zapytanie przenosi na ekran logowania z komunikatem „Sesja wygasła po 30 minutach bez aktywności. Zaloguj się ponownie.” i powrotem do poprzedniego adresu po zalogowaniu.
- **Nagłówki bezpieczeństwa w Caddy** (NF-12, OWASP ASVS V14):
  - `Content-Security-Policy` z `default-src 'self'`, `img-src 'self' data: blob:`, `media-src 'self' blob:` i `frame-ancestors 'none'`;
  - `X-Content-Type-Options`, `Referrer-Policy: no-referrer`, `Permissions-Policy`;
  - `Cache-Control: no-store` dla `/api/*`.
- **Fonty są w paczce aplikacji** (Fontsource), bo serwer on-premise nie łączy się z internetem.

## Kierunek wizualny

Przedmiot: stanowisko montażowe w redakcji, na którym redaktor decyduje, co ukryć, zanim materiał wyjdzie na antenę. Odbiorca pracuje długo i uważnie, w języku montażystów: ścieżki, oś czasu, kod czasowy, klatka. Najważniejsze zadanie interfejsu to pewność: wynik pokazuje dokładnie to, co zobaczy widz, a każda zmiana jest od razu widoczna.

- **Motyw przewodni: pasek zaczernienia.** Maska w Velum jest zawsze nieprzezroczystym blokiem (WF-17), więc interfejs używa tego samego znaku:
  - znak aplikacji to pełny prostokąt;
  - maski na osi czasu to pełne bloki;
  - w trybie „Wynik” maska jest pełną plamą koloru sygnałowego, nigdy kreskowaniem ani rozmyciem.
  
  To jedyny odważny element; reszta jest cicha i uporządkowana.
- **Kolor:**

  | Nazwa | Wartość | Rola |
  |---|---|---|
  | Papier | `#EEF1F4` | tło aplikacji (chłodna szarość, bez ciepłego kremu) |
  | Karta | `#FFFFFF` | panele i formularze |
  | Tusz | `#18212E` | tekst; kontrast z Papierem 14,3:1 |
  | Stół | `#2B3138` | tło odtwarzacza i osi czasu (neutralna szarość reżyserki, żeby nie fałszować barw obrazu) |
  | Prusy | `#1F4E8C` | akcje główne, odnośniki, obrys fokusu na jasnym tle; z bielą 8,3:1 |
  | Sygnał | `#F2B705` | maska (kolor taśmy cenzorskiej, jak na szkicu w rozdz. 8.2), obrys fokusu na ciemnym tle; tylko jako wypełnienie z tekstem w kolorze Tusz (8,9:1), nigdy jako kolor tekstu na jasnym tle |

  - Kolory kategorii na osi czasu (kontrast z tłem Stołu od 5,2:1 do 6,4:1, wymagane 3:1 według WCAG 1.4.11):
    - twarze `#7FB2F0`;
    - tekst i tablice `#F0A35E`;
    - ręczne `#C9A6F2`;
    - głos osób postronnych `#A9B3BE`;
    - wycięte słowa `#FF7A70`.
  - Reporter (maska wyłączona) ma zielony obrys `#4CC38A`, a ścieżka „do sprawdzenia” pomarańczowy znacznik z napisem, nie tylko kolorem (WCAG 1.4.1).
- **Typografia:**
  - Atkinson Hyperlegible Next (krój zaprojektowany z myślą o czytelności dla osób słabowidzących, z pełnym zestawem polskich znaków) do całego interfejsu;
  - Atkinson Hyperlegible Mono wyłącznie do kodów czasowych i numerów klatek, bo to dane wyrównywane w kolumnach;
  - skala 14 / 16 / 20 / 25 / 31 px (stosunek 1,25), tekst 16 px z interlinią 1,5, nagłówki półgrube 600, bez wersalików w etykietach.
- **Układ:**
  - Górny pasek jak na szkicu: znak i nazwa po lewej, nawigacja zależna od roli, użytkownik i „Wyloguj” po prawej.
  - Treść wyrównana do lewej, szerokość robocza od 1366 px.
  - Formularze w jednej kolumnie do 72 znaków. Ekran nowego zadania w dwóch kolumnach jak na szkicu A: źródło i reporter po lewej, kategorie i retencja po prawej.
  - Przegląd (szkic B):
    ```
    ┌ Przegląd: wywiad_rynek_0312.mp4 · partia 1/3 · do przeglądu ─────────────┐
    │ ┌──────── odtwarzacz (Stół) ───────────┐ ┌ Obiekty (14) ───────────────┐ │
    │ │   [maski]                            │ │ ☑ Twarz 1  00:00:05–00:01:40 │ │
    │ │                                      │ │ ☐ Twarz 4  reporter          │ │
    │ │ ▶ 00:04:12:08 / 00:27:40  Oryg|Wynik │ │ ☑ Twarz 5  do sprawdzenia    │ │
    │ └──────────────────────────────────────┘ ├ Transkrypcja ───────────────┤ │
    │ ┌ oś czasu (Stół) ──────────────────────┐ │ …nazywam się [usunięto] …   │ │
    │ │ Twarze   ███   ████                   │ └─────────────────────────────┘ │
    │ │ Tekst       ██      ███               │                                 │
    │ │ Ręczne                                │                                 │
    │ │ Głos      ██████████                  │                                 │
    │ │ Wycięte    ▌    ▌  ▌                  │                                 │
    │ └───────────────────────────────────────┘                                 │
    │ Po zatwierdzeniu oryginał zostaje w sejfie 3 dni.   [Odrzuć] [Zatwierdź…] │
    └──────────────────────────────────────────────────────────────────────────┘
    ```
    Pasek decyzji jest przyklejony do dołu okna, żeby redaktor nie musiał przewijać do przycisków.
- **Ruch:** tylko w odpowiedzi na działanie (otwarcie okna dialogowego, pojawienie się komunikatu) i wyłączony przy `prefers-reduced-motion`.
- **Teksty:** zdania, czasowniki w trybie rozkazującym na przyciskach („Zatwierdź i eksportuj”, „Wyłącz maskę”), ta sama nazwa akcji w przycisku i komunikacie. Komunikaty o błędach mówią, co się stało i co zrobić, bez przeprosin.

## Integracja z M5

M5 powstaje równolegle na osobnej gałęzi. Punkty styku i kolejność przy scalaniu:

1. **Migracje Alembic.** M6 dodaje migrację `0006_review` (`down_revision = "0005"`). Jeśli M5 też doda migrację po `0005`, gałąź scalana jako druga zmienia swoje `down_revision` na migrację drugiej gałęzi. Test `test_migrations_single_head` w CI wykrywa dwie głowy.
2. **`Word.edited`** dochodzi do kontraktu z wartością domyślną, więc kod M5 tworzący `Word` bez tego pola dalej działa.
3. **`AudioRedactor`** (nowy protokół w `velum_engine.analyzers`): `process(source, info, segments, config, out_stream)` → dźwięk podglądu.
   - M6 daje `PassthroughAudioRedactor`, który tylko przekodowuje do AAC.
   - Po scaleniu M5 podglądy dostają redaktora dźwięku z M5, a interfejs przestaje pokazywać informację o braku zmian dźwięku (flaga `preview_audio_processed` w odpowiedzi API).
4. **Próbka głosu profilu reportera (WF-42, T-28).** Formularz profilu w M6 obsługuje tylko zdjęcia. Po scaleniu M5 dochodzi pole próbki głosu, zgodnie z kształtem API z M5.
5. **Transkrypcja.** Do czasu scalenia M5 zadania nie mają segmentów mowy, więc panel transkrypcji pokazuje stan pusty. Testy frontendu używają atrap z segmentami.

## Ograniczenia globalne

- **Język (NF-17):** 100% tekstów interfejsu po polsku, także `aria-label`, `title`, komunikaty walidacji przeglądarki (własne komunikaty zamiast domyślnych), formaty dat (`pl-PL`, strefa `Europe/Warsaw`) i liczb (przecinek dziesiętny). `<html lang="pl">`.
- **Dostępność (NF-16):**
  - kontrast tekstu co najmniej 4,5:1, elementów interfejsu 3:1;
  - każda funkcja dostępna z klawiatury, z widocznym fokusem (obrys 3 px w kolorze Prusy albo Sygnał na ciemnym tle);
  - etykiety dla czytników ekranu i nagłówki w kolejności, bez pułapek fokusu poza oknami dialogowymi;
  - odnośnik „Przejdź do treści”;
  - `vitest-axe` bez naruszeń w każdym widoku, a Playwright z axe bez błędów krytycznych i poważnych na działającym stosie.
- **Przeglądarki (NF-18):** Chrome, Edge i Firefox w dwóch ostatnich wersjach, szerokość od 1366 px. Playwright uruchamia testy w Chromium i Firefoksie.
- **Wydajność przeglądu (NF-09):** 95% operacji w widoku przeglądu w czasie do 1 s:
  - zmiana trybu, przewinięcie i korekta są aktualizowane od razu (optymistycznie);
  - ramki masek wczytuje się oknami po 10 s materiału;
  - odpowiedzi API korekt poniżej 200 ms na danych z 30 min materiału.
- **Bezpieczeństwo:**
  - żadnych danych z API w `localStorage`;
  - sesja tylko w ciasteczku `HttpOnly` (z M1);
  - każde zapytanie zmieniające stan idzie z tego samego origin (ochrona CSRF z M1 działa bez zmian);
  - frontend nie dostaje i nie wyświetla wektorów cech ani klucza.
- **Dane osobowe:** transkrypcja i podglądy są danymi pośrednimi zaszyfrowanymi kluczem zadania i znikają po retencji (WF-37). Szczegóły audytu nie zawierają treści słów ani nazw plików.
- **Proces:** komunikaty po polsku. Ruff (`check` i `format --check`), `npm run lint`, `npm test` i `tsc -b` bez błędów. Małe commity w formacie Conventional Commits na gałęzi `feat/m6-interfejs`. W łańcuchach poleceń zawsze `set -o pipefail`.

## Przegląd ryzyk

1. **Seria korekt podczas renderu podglądu.**
   - Render starszej wersji nie może nadpisać nowszej: wersja jest zapisywana razem z plikiem, a starszy wynik jest odrzucany.
   - Odtwarzacz nie może pokazać nieaktualnego podglądu jako aktualnego: adres pliku zawiera wersję, a do czasu odświeżenia widoczna jest nakładka i informacja.
   - Testy w Task 7 i 13.
2. **Korekta zadania, które w tej samej chwili zatwierdza inny redaktor.** Korekta blokuje wiersz zadania (`FOR UPDATE`) i sprawdza stan, więc po zatwierdzeniu dostaje 409 „Zadanie nie jest już w przeglądzie”, a render używa stanu z chwili zatwierdzenia. Testy w Task 3.
3. **Ręczna maska w trakcie śledzenia w chwili zatwierdzenia.** Zatwierdzenie jest odrzucane (409 „Poczekaj na zakończenie śledzenia ręcznych masek”), bo wynik nie miałby pełnej maski. Testy w Task 5.
4. **Nagranie pionowe i klatki o zmiennym fps.**
   - Nakładka przelicza ramki z układu zapisu na obraz wyświetlany (`rotation`), tak jak geometria z M4.
   - Numer klatki wynika z indeksu klatki, a nie z `czas × fps`: API przeglądu podaje znaczniki czasu klatek w podglądzie.
   - Testy w Task 2 i 12.
5. **Przerwane wysyłanie dużego pliku.** Odświeżenie strony nie gubi wysyłki: interfejs pyta `GET /api/uploads/{id}` i wznawia od `received`, jeśli użytkownik wskaże ten sam plik (nazwa i rozmiar się zgadzają). Testy w Task 10.

## Poza zakresem

- statystyki, wnioski o odzyskanie, ZIP partii i raport anonimizacji (M7);
- transmisje na żywo (M8): pozycja „Transmisje” nie pojawia się w nawigacji, dopóki nie istnieje;
- ponowienie zadania po błędzie (M3 pkt 7);
- samodzielna zmiana hasła po pierwszym logowaniu: API jej nie przewiduje, hasło resetuje administrator.

---

### Task 1: model danych przeglądu i migracja

**Pliki:**
- Zmień: `backend/app/models/analysis.py`, `backend/app/models/job.py`, `backend/app/models/__init__.py`, `engine/velum_engine/contract.py`, `backend/app/analysis_store.py`, `backend/app/audit.py`
- Utwórz: `backend/migrations/versions/0006_review.py`, `backend/tests/test_review_models.py`, `backend/tests/test_migrations.py`

**Interfejsy:**
- `contract.Word.edited: bool = False` (na końcu listy pól).
- `contract.TrackingState(StrEnum)`: `w_toku`, `gotowe`, `blad`.
- `Track`:
  - `tracking: TrackingState | None` (`None` dla ścieżek automatycznych bez zleconego śledzenia);
  - `tracking_first`, `tracking_last: int | None` (żądany zakres zleconego śledzenia: do tyłu i do przodu), `tracking_hold: bool` (maska zostaje do granicy po zgubieniu obiektu), `tracking_at` (chwila zlecenia, identyfikuje zlecenie);
  - `first_frame: int`, `last_frame: int` (jawne kolumny do sortowania i zakresu bez odszyfrowywania; wypełniane przez `save_result`).
- `Job`:
  - `corrections: int = 0`;
  - `preview_version: int = 0` (rośnie przy każdej korekcie);
  - `preview_original: bool = False` (podgląd oryginału zapisany);
  - `preview_result_version: int | None` (wersja zapisanego podglądu wyniku);
  - `preview_error: str | None`.
- `analysis_store`:
  - `load_track_rows(db, vault, job_id) -> list[tuple[Track, list[Box]]]`;
  - `replace_boxes(db, vault, row, boxes)`;
  - `load_segment_rows(...)`, `replace_words(...)`;
  - zapis aktualizuje `first_frame` i `last_frame`.
- `Action`: `JOB_REVIEW_OPENED = "job.review_opened"`, `JOB_CORRECTED = "job.corrected"`.

- [x] **Krok 1:** testy:
  - `test_word_edited_defaults_false`;
  - `test_save_result_sets_frame_range`;
  - `test_replace_boxes_updates_range_and_ciphertext` (szyfrogram inny, `first_frame`/`last_frame` nowe);
  - `test_migrations_single_head` (skrypt Alembic ma jedną głowę);
  - `test_upgrade_downgrade_0006` (na Postgresie z fixture `db`).
- [x] **Krok 2:** `uv run pytest backend/tests/test_review_models.py backend/tests/test_migrations.py -q` → FAIL.
- [x] **Krok 3:** implementacja; migracja wypełnia `first_frame`/`last_frame` istniejących ścieżek zerami tylko wtedy, gdy nie da się ich wyliczyć bez klucza (dane z M4 na stosach deweloperskich: ścieżki są przeliczane przez `save_result` przy następnej analizie, a stare zadania mają tylko listę bez zakresów).
- [x] **Krok 4:** → PASS.
- [x] **Krok 5:** commity: `feat(engine): oznaczaj słowa zmienione przez redaktora`, `feat(db): dodaj pola przeglądu, korekt i podglądu zadania`.

### Task 2: odczyt przeglądu (WF-24, T-25)

**Pliki:**
- Utwórz: `backend/app/api/review.py`, `backend/app/review.py` (logika bez HTTP), `backend/tests/test_review_read_api.py`
- Zmień: `backend/app/main.py`, `backend/app/sessions.py` (znaczniki sesji)

**Interfejsy:**
- `GET /api/jobs/{id}/review` (Redaktor; Operator dla własnych):
  - `job` jak w `JobOut`;
  - `media`: `fps` (ułamek), `frame_count`, `width`, `height`, `rotation`, `duration_ms`;
  - `tracks`: lista `{id, category, label, source, enabled, is_reporter, needs_review, confidence, first_frame, last_frame, tracking}`. `label` to numer kolejny w kategorii po `first_frame` („Twarz 3”), stały dla zadania.
  - `segments`: lista `{id, speaker, is_reporter, start_ms, end_ms, words: [{index, text, start_ms, end_ms, is_pii, pii_type, redacted, edited}]}`;
  - `preview`: `{original: bool, result_version: int | None, version: int, audio_processed: bool, error: str | None}`;
  - `can_edit`: `true` dla Redaktora w stanie `do_przegladu`.
  
  Dostępny w stanach od `do_przegladu` do `gotowe`, dopóki istnieje klucz zadania. Po retencji: 410 „Dane przeglądu zostały usunięte po upływie retencji”. Przed analizą: 409 „Analiza jeszcze trwa”.
- `GET /api/jobs/{id}/boxes?from_frame=&to_frame=`: ramki wszystkich ścieżek w zakresie (najwyżej 1500 klatek, inaczej 422), `{track_id: [[frame, x, y, w, h], …]}`.
- `GET /api/jobs/{id}/frames?from_frame=&to_frame=`: znaczniki czasu klatek w ms (z indeksu zapisanego w czasie analizy, Task 6), potrzebne do mapowania czasu odtwarzacza na numer klatki przy zmiennym fps.
- Audyt `job.review_opened` raz na sesję i zadanie.

- [x] **Krok 1:** testy:
  - `test_review_lists_tracks_segments_and_media` (T-25: wszystkie cztery części widoku w jednej odpowiedzi);
  - `test_review_labels_are_stable_per_category`;
  - `test_operator_sees_only_own_review`;
  - `test_admin_and_iod_get_403`;
  - `test_review_before_analysis_is_409`;
  - `test_review_after_shred_is_410`;
  - `test_boxes_window_limits` (1501 klatek → 422);
  - `test_review_opened_audited_once_per_session` (bez nazwy pliku w `details`).
- [x] **Krok 2:** → FAIL.
- [x] **Krok 3:** implementacja.
- [x] **Krok 4:** → PASS.
- [x] **Krok 5:** commity: `feat(api): udostępniaj dane widoku przeglądu`, `feat(api): podawaj ramki masek oknami klatek`.

### Task 3: korekty redaktora (WF-25, T-12)

**Pliki:**
- Zmień: `backend/app/api/review.py`, `backend/app/review.py`, `backend/app/jobs.py`
- Utwórz: `backend/tests/test_review_corrections_api.py`

**Interfejsy (tylko Redaktor, tylko `do_przegladu`, blokada `FOR UPDATE` wiersza zadania):**
- `PATCH /api/jobs/{id}/tracks/{track_id}` z `{enabled?: bool, first_frame?: int, last_frame?: int}`:
  - zmiana `enabled` wyłącza albo przywraca maskę; wyłączenie ścieżki `needs_review` czyści flagę, bo redaktor ją sprawdził;
  - skrócenie zakresu przycina ramki;
  - wydłużenie zleca śledzenie (Task 5) i ustawia `tracking = w_toku`;
  - zakres musi leżeć w `[0, frame_count)` i `first ≤ last`, inaczej 422.
- `POST /api/jobs/{id}/tracks` z `{frame, x, y, w, h, last_frame?: int}` (ramka w układzie zapisu, minimum 4×4 px, w kadrze): nowa ścieżka `recznie` / `redaktor` z jedną ramką i `tracking = w_toku`; 201 z wpisem jak w `tracks`.
- `DELETE /api/jobs/{id}/tracks/{track_id}`: tylko ścieżki ręczne (ścieżkę automatyczną się wyłącza, nie usuwa), inaczej 409.
- `PATCH /api/jobs/{id}/segments/{segment_id}/words/{index}` z `{redacted: bool}`: ustawia `redacted` i `edited = True`.
- Każda korekta:
  - `jobs.corrections += 1` i `preview_version += 1`;
  - zlecenie podglądu wyniku (Task 7);
  - audyt `job.corrected` z `details = {"kind": "track_disabled" | "track_enabled" | "track_range" | "manual_added" | "manual_removed" | "word_redacted" | "word_restored", "category": …}`.
- Zatwierdzenie (`POST /approve`) odrzuca zadanie z którąkolwiek ścieżką w stanie `w_toku`: 409 „Poczekaj na zakończenie śledzenia ręcznych masek”.

- [x] **Krok 1:** testy:
  - `test_disable_track_excludes_it_from_render` (T-12: po zatwierdzeniu `run_render` nie maskuje wyłączonej ścieżki — sprawdzenie pikseli wyniku jak w `test_render.py`);
  - `test_manual_track_is_masked_after_approval` (T-12, z atrapą trackera);
  - `test_export_impossible_before_approval` (T-12: `GET /result` → 404 w `do_przegladu`, także po korektach);
  - `test_operator_cannot_correct` (403, T-02);
  - `test_correction_after_approval_is_409`;
  - `test_trim_range_drops_boxes`;
  - `test_extend_range_requests_tracking`;
  - `test_range_out_of_bounds_is_422`;
  - `test_delete_auto_track_is_409`;
  - `test_word_toggle_sets_edited`;
  - `test_corrections_counted_and_audited_without_text`;
  - `test_approve_blocked_while_tracking`.
- [x] **Krok 2:** → FAIL.
- [x] **Krok 3:** implementacja.
- [x] **Krok 4:** → PASS.
- [x] **Krok 5:** commity: `feat(api): wyłączaj i przywracaj maski obiektów`, `feat(api): zmieniaj zakres czasu maski`, `feat(api): dodawaj i usuwaj ręczne maski`, `feat(api): przywracaj i wycinaj słowa transkrypcji`, `fix(jobs): nie zatwierdzaj zadania w trakcie śledzenia masek`.

### Task 4: śledzenie ręcznej maski w silniku

**Pliki:**
- Utwórz: `engine/velum_engine/vision/manual.py`, `engine/tests/test_vision_manual.py`
- Zmień: `engine/velum_engine/models.py` (model `object_tracking_vittrack_2023sep.onnx`), `engine/velum_engine/vision/settings.py`, `docs/licencje.md`

**Interfejsy:**
- `follow(source: BinaryIO, info: MediaInfo, start: Box, *, until: int, backward: bool = False, settings: VisionSettings, progress: Progress) -> list[Box]`:
  - zwraca ramki od `start.frame` do `until` włącznie (albo w dół przy `backward`);
  - koniec wcześniej, gdy wynik trackera jest poniżej `manual_min_score = 0.3` przez `ceil(0.5 × fps)` kolejnych klatek;
  - w klatkach z niskim wynikiem ramka zostaje w ostatnim pewnym położeniu;
  - `hold_to_end: bool` wymusza ramki do `until` także po zgubieniu (wydłużenie zakresu).
- Do przodu dekoduje od najbliższej klatki kluczowej przed `start.frame`. Do tyłu dekoduje odcinkami po 2 s wstecz i podaje klatki trackerowi w odwrotnej kolejności (pamięć ograniczona do jednego odcinka).
- Tracker dostaje klatki w układzie zapisu, a ramki zostają w tym układzie (bez obrotu, bo tracker nie zależy od orientacji).

- [x] **Krok 1:** testy na syntetycznym materiale (`velum_engine.testing.make_media` z poruszającym się prostokątem z teksturą):
  - `test_follow_tracks_moving_object` (`@pytest.mark.models`): IoU z prawdziwym położeniem co najmniej 0,5 w każdej klatce;
  - `test_follow_stops_when_object_disappears` (`models`);
  - `test_follow_backward` (`models`);
  - `test_hold_to_end_keeps_last_box` (z atrapą trackera);
  - `test_follow_respects_until`;
  - `test_progress_reported`.
- [x] **Krok 2:** → FAIL.
- [x] **Krok 3:** implementacja; wpis w `docs/licencje.md` (VitTrack, Apache-2.0, `opencv_zoo`).
- [x] **Krok 4:** `uv run python -m velum_engine.models fetch .models`, → PASS.
- [x] **Krok 5:** commity: `feat(engine): pobieraj model trackera VitTrack`, `feat(vision): śledź ręcznie zaznaczony obiekt`.

### Task 5: zlecenie śledzenia w workerze

**Pliki:**
- Zmień: `backend/app/processing.py`, `backend/app/tasks.py`, `backend/app/worker.py`
- Utwórz: `backend/tests/test_manual_tracking.py`

**Interfejsy:**
- Zadanie Celery `velum.track` (kolejka `processing`) z `(job_id, track_id, request_id)`:
  - śledzi od skrajnych ramek ścieżki do `tracking_first` (do tyłu) i `tracking_last` (do przodu);
  - scala ramki ze ścieżką, ustawia `tracking = gotowe` i zleca podgląd wyniku;
  - `request_id` to wartość `preview_version` z chwili zlecenia: spóźniony wynik starszego zlecenia dla tej samej ścieżki jest odrzucany.
- Błąd albo zadanie wyszło z `do_przegladu`: `tracking = blad` (ścieżka zostaje z dotychczasowymi ramkami, więc maskuje co najmniej klatkę początkową); interfejs pozwala zlecić ponownie przez `PATCH` zakresu.
- Watchdog: ścieżka w `w_toku` dłużej niż `VELUM_JOB_STALE_S` bez postępu → `blad`.

- [x] **Krok 1:** testy:
  - `test_track_task_extends_manual_track`;
  - `test_track_task_failure_marks_error_and_keeps_start_box`;
  - `test_stale_tracking_marked_error`;
  - `test_tracking_after_approval_is_ignored`.
- [x] **Krok 2:** → FAIL.
- [x] **Krok 3:** implementacja.
- [x] **Krok 4:** → PASS.
- [x] **Krok 5:** commit: `feat(processing): śledź ręczne maski w workerze`.

### Task 6: podglądy w silniku i zapis do sejfu

**Pliki:**
- Utwórz: `engine/velum_engine/preview.py`, `engine/tests/test_preview.py`, `backend/tests/test_vault_sealed_writer.py`
- Zmień: `engine/velum_engine/pipeline.py` (odbiorca klatek w `analyze`), `engine/velum_engine/analyzers.py` (`AudioRedactor`, `PassthroughAudioRedactor`), `backend/app/vault/stream.py` (`SealedWriter`), `backend/app/vault/service.py` (`open_blob_writer`, `blob_reader`)

**Interfejsy:**
- `preview.PreviewEncoder(out: BinaryIO, info: MediaInfo)`:
  - kontekst `with`;
  - `add_frame(index, frame)` dla klatek dekodowanych przez pipeline;
  - dźwięk przez `AudioRedactor`;
  - ta sama podstawa czasu i `pts` co źródło;
  - skalowanie do dłuższego boku 1280 px z parzystymi wymiarami i obrót przez `set_display_rotation`.
- `preview.render_preview(source, info, tracks, segments, config, out, *, redactor: AudioRedactor, progress)`: podgląd wyniku z maskami `pipeline._masked` (maska liczona w pełnej rozdzielczości przed skalowaniem).
- `pipeline.analyze(..., on_frame: Callable[[int, av.VideoFrame], None] | None = None)` dla podglądu oryginału. Dla MP3 podgląd to sam dźwięk w M4A (AAC).
- `pipeline.frame_times(...)`: indeks znaczników czasu klatek (ms) zapisany jako zaszyfrowany blob `frames.json` przy analizie (Task 2, `GET /frames`).
- `stream.SealedWriter(dst: BinaryIO, key, aad_base)`: obiekt plikowy z `write`, `seek` i `tell`:
  - `seek` w obrębie pierwszej porcji albo na koniec, inne → `VaultFormatError`;
  - `close` zapisuje pierwszą porcję i znacznik ostatniej porcji.
- `Vault.open_blob_writer(job_id, name)` i `Vault.blob_reader(job_id, name) -> DecryptingReader` z `seek` (odczyt od dowolnej porcji).

- [x] **Krok 1:** testy:
  - `test_sealed_writer_roundtrip_with_header_patch`;
  - `test_sealed_writer_rejects_seek_into_sealed_chunk`;
  - `test_sealed_writer_small_file_single_chunk`;
  - `test_blob_reader_seek_matches_plain`;
  - `test_preview_original_is_h264_aac_mp4_same_frame_count` (także dla źródła H.265 MOV i pionowego);
  - `test_preview_result_has_masks` (piksele pod ramką mają kolor maski po przeskalowaniu);
  - `test_preview_never_writes_plaintext` (katalog tymczasowy i katalog zadania bez fragmentów jawnej treści);
  - `test_analyze_feeds_preview_frames_once`.
- [x] **Krok 2:** → FAIL.
- [x] **Krok 3:** implementacja.
- [x] **Krok 4:** → PASS.
- [x] **Krok 5:** commity: `feat(vault): zapisuj pliki z poprawką nagłówka bez jawnej treści na dysku`, `feat(vault): czytaj zaszyfrowane pliki od dowolnego miejsca`, `feat(engine): twórz podgląd oryginału w trakcie analizy`, `feat(engine): renderuj podgląd wyniku`.

### Task 7: podglądy w workerze i odtwarzanie przez API

**Pliki:**
- Zmień: `backend/app/processing.py`, `backend/app/tasks.py`, `backend/app/api/review.py`
- Utwórz: `backend/app/ranges.py` (parsowanie `Range`), `backend/tests/test_preview_api.py`, `backend/tests/test_preview_processing.py`

**Interfejsy:**
- `run_analysis` zapisuje `preview-original.mp4` (albo `.m4a`) i `frames.json`, ustawia `preview_original = True`, a po analizie zleca `velum.preview`.
- Zadanie `velum.preview(job_id, version)`:
  - pomija zlecenie, gdy `version < preview_version` albo zadanie nie jest w `do_przegladu`;
  - pisze `preview-result-<version>.mp4`, a po sukcesie ustawia `preview_result_version` i usuwa starsze wersje;
  - przy błędzie zapisuje `preview_error`, nie zmienia stanu zadania.
- `GET /api/jobs/{id}/preview/original` i `GET /api/jobs/{id}/preview/result?v=<wersja>`:
  - `Range` (jeden zakres, 206 z `Content-Range`; bez nagłówka 200), `Accept-Ranges: bytes`;
  - `Content-Type: video/mp4` albo `audio/mp4`;
  - `Cache-Control: private, no-store`;
  - nieaktualna wersja → 404;
  - uprawnienia jak odczyt przeglądu, bez wpisu w audycie (audytowane jest otwarcie przeglądu).
- Rozmiar jawnej treści do `Content-Length` wynika z rozmiaru pliku w sejfie (porcje stałej długości).

- [x] **Krok 1:** testy:
  - `test_range_parsing` (`bytes=0-`, `bytes=100-199`, `bytes=-500`, wiele zakresów → 416);
  - `test_preview_streams_partial_content` (bajty równe jawnemu podglądowi);
  - `test_preview_result_stale_version_404`;
  - `test_old_preview_task_does_not_overwrite_new`;
  - `test_preview_failure_keeps_job_in_review`;
  - `test_preview_deleted_with_job_shred`.
- [x] **Krok 2:** → FAIL.
- [x] **Krok 3:** implementacja.
- [x] **Krok 4:** → PASS.
- [x] **Krok 5:** commity: `feat(processing): renderuj podglądy przeglądu w workerze`, `feat(api): odtwarzaj podglądy z sejfu z obsługą Range`.

### Task 8: drobne zmiany API i nagłówki bezpieczeństwa

**Pliki:**
- Zmień: `backend/app/api/audit.py` (`user_login`, filtr `action` z prefiksem, zakres dat `from`/`to`), `backend/app/api/jobs.py` (filtr wielu stanów `status=a&status=b`), `deploy/Caddyfile`, `backend/tests/test_audit_api.py`, `backend/tests/test_jobs_api.py`, `backend/tests/test_deploy_limits.py`

- [x] **Krok 1:** testy:
  - `test_audit_entries_include_login`;
  - `test_audit_filters_by_date`;
  - `test_jobs_filter_many_statuses`;
  - `test_caddy_sets_security_headers` (parsowanie `Caddyfile` jak w `test_deploy_limits`).
- [x] **Krok 2:** → FAIL.
- [x] **Krok 3:** implementacja.
- [x] **Krok 4:** → PASS.
- [x] **Krok 5:** commity: `feat(api): podawaj login w dzienniku audytu i filtruj po dacie`, `feat(api): filtruj zadania po kilku stanach`, `build(deploy): dodaj nagłówki bezpieczeństwa`.

### Task 9: fundament frontendu

**Pliki:**
- Zmień: `frontend/package.json`, `frontend/vite.config.ts` (proxy `/api` w trybie deweloperskim na `https://localhost`), `frontend/src/main.tsx`, `frontend/src/App.tsx`, `frontend/src/index.css`, `frontend/src/test/setup.ts`, `frontend/.oxlintrc.json`, `frontend/index.html`
- Utwórz:
  - `frontend/src/styles/tokens.css`;
  - `frontend/src/api/client.ts` (`apiFetch`, `ApiError` z polem `detail`, obsługa 401);
  - `frontend/src/api/types.ts`;
  - `frontend/src/auth/AuthProvider.tsx`, `frontend/src/auth/RequireRole.tsx`;
  - `frontend/src/layout/AppShell.tsx` (górny pasek, nawigacja zależna od roli, „Przejdź do treści”, region komunikatów);
  - `frontend/src/components/` (`Button`, `Field`, `Dialog`, `Toast`, `Checkbox`, `RadioGroup`, `Select`, `ProgressBar`, `StatusBadge`, `Timecode`) na prymitywach Radix;
  - `frontend/src/format.ts` (daty, rozmiary, czasy, kody czasowe po polsku);
  - `frontend/src/test/server.ts` (MSW), `frontend/src/test/render.tsx` (`renderWithProviders`), `frontend/src/test/axe.ts`.

**Interfejsy:**
- `apiFetch<T>(path, init?)`:
  - JSON albo `undefined` dla 204;
  - błąd jako `ApiError(status, detail)`, gdzie `detail` to tekst z backendu albo połączone komunikaty walidacji 422;
  - 401 wywołuje zdarzenie `velum:unauthorized`, które `AuthProvider` zamienia na przejście do logowania.
- Nawigacja:
  - Operator: „Zadania”, „Nowe zadanie”;
  - Redaktor: „Zadania”, „Nowe zadanie”;
  - Administrator: „Konta”, „Retencja”, „Reporterzy”, „Dziennik audytu”;
  - IOD: „Dziennik audytu”.

- [x] **Krok 1:** testy:
  - `apiFetch` (komunikat 422, zdarzenie 401);
  - `format` (`formatDuration(3725) === "1:02:05"`, rozmiar `1,5 GB`, data `9 grudnia 2026, 14:05`);
  - `AppShell` (nawigacja według roli, odnośnik do treści, bez naruszeń axe);
  - `RequireRole` (inna rola → strona „Brak dostępu”).
- [x] **Krok 2:** `npm test` → FAIL.
- [x] **Krok 3:** zależności (`@radix-ui/react-*`, `react-router`, `@tanstack/react-query`, `qrcode`, `@fontsource/atkinson-hyperlegible-next`, `@fontsource/atkinson-hyperlegible-mono`; dev: `msw`, `vitest-axe`, `@testing-library/user-event`, `@playwright/test`, `@axe-core/playwright`), tokeny z sekcji „Kierunek wizualny”, implementacja. Licencje paczek do `docs/licencje.md`.
- [x] **Krok 4:** `npm run lint && npm test && npm run build` → PASS.
- [x] **Krok 5:** commity: `build(frontend): dodaj biblioteki interfejsu i testów`, `feat(frontend): dodaj system wizualny i komponenty podstawowe`, `feat(frontend): dodaj klienta API, sesję i układ aplikacji`.

### Task 10: logowanie, pierwsze logowanie i 2FA (WF-01, WF-03, WF-04)

**Pliki:**
- Utwórz: `frontend/src/pages/auth/LoginPage.tsx`, `frontend/src/pages/auth/ChangePasswordStep.tsx`, `frontend/src/pages/auth/TotpSetupStep.tsx`, `frontend/src/pages/auth/TotpStep.tsx` i testy obok

**Zachowanie:**
- Krok hasła → `next` z API wybiera kolejny krok:
  - `change_password`: obecne i nowe hasło dwa razy, wymagania hasła widoczne przed wysłaniem;
  - `setup_totp`: kod QR generowany lokalnie z `otpauth_uri`, sekret do przepisania z przyciskiem „Kopiuj”, pole kodu;
  - `totp`: pole kodu z `inputmode="numeric"` i `autocomplete="one-time-code"`.
- Blokada konta: komunikat z backendu.
- Po zalogowaniu powrót do adresu sprzed wygaśnięcia sesji.
- Fokus na nagłówku nowego kroku, błędy powiązane z polem (`aria-describedby`) i ogłaszane.

- [x] **Krok 1:** testy (MSW):
  - pełne pierwsze logowanie (T-21 w interfejsie);
  - błędny, potem poprawny kod (T-01);
  - komunikat wygaśnięcia sesji i powrót do adresu;
  - kod QR ma tekst alternatywny i sekret obok;
  - axe na każdym kroku.
- [x] **Krok 2:** → FAIL.
- [x] **Krok 3:** implementacja.
- [x] **Krok 4:** → PASS.
- [x] **Krok 5:** commity: `feat(frontend): logowanie hasłem i kodem TOTP`, `feat(frontend): pierwsze logowanie ze zmianą hasła i konfiguracją 2FA`.

### Task 11: nowe zadanie i wysyłanie plików (WF-05–WF-10, szkic A)

**Pliki:**
- Utwórz: `frontend/src/upload/uploader.ts` (porcje, wznawianie), `frontend/src/pages/jobs/NewJobPage.tsx`, `frontend/src/pages/jobs/FileQueue.tsx`, `frontend/src/pages/jobs/JobConfigForm.tsx` i testy

**Zachowanie:**
- Wybór 1–10 plików przyciskiem albo przeciągnięciem. Strefa upuszczania jest dodatkiem do przycisku, nie jedyną drogą (WCAG 2.1.1).
- Każdy plik:
  - `POST /api/uploads`, porcje po `chunk_bytes` z `Upload-Offset`, potem `complete`;
  - postęp, wstrzymanie, wznowienie, usunięcie;
  - po błędzie sieci trzy próby ponowienia z narastającym odstępem, potem przycisk „Wznów”;
  - błąd 422 z przyczyną (WF-05) przy pliku.
- Stan wysyłki w `sessionStorage` (tylko `id`, nazwa, rozmiar i `lastModified`, bez danych pliku). Po odświeżeniu strony interfejs proponuje wznowienie po ponownym wskazaniu tego samego pliku.
- Konfiguracja:
  - kategorie z opisami ze szkicu;
  - przy MP3 w partii informacja „Dla MP3 dostępna tylko kategoria Głos”, a profile bez próbki głosu niedostępne dla partii z MP3;
  - język (polski, angielski, automatycznie);
  - reporterzy (lista wyboru wielokrotnego);
  - tryb ścisły tekstu, wygląd maski (wypełnienie albo pikselizacja), sygnał w miejscu słów (bip albo cisza);
  - retencja: wartość i jednostka w granicach z `GET /api/settings/retention`, z opisem „Liczona od zatwierdzenia wyniku przez redaktora. Po upływie: trwałe usunięcie klucza i danych, odzyskanie oryginału niemożliwe.”
- Przycisk „Uruchom anonimizację (N pliki)” aktywny, gdy co najmniej jeden plik jest sprawdzony. Polska odmiana liczebników (1 plik, 2–4 pliki, 5+ plików) przez `Intl.PluralRules`.
- Wynik `POST /api/jobs`: zadania utworzone i odrzucone z przyczyną, przejście do listy z filtrem partii.

- [x] **Krok 1:** testy:
  - `uploader`: porcje i przesunięcia, wznowienie od `received`, ponowienie po błędzie, porcja niebędąca wielokrotnością 1 MiB tylko na końcu;
  - strona: partia MP4 + MP3 blokuje kategorie i profile bez głosu; 422 przy pliku AVI (T-22); retencja poza zakresem (T-27, komunikat z backendu); odmiana liczebników;
  - axe.
- [x] **Krok 2:** → FAIL.
- [x] **Krok 3:** implementacja.
- [x] **Krok 4:** → PASS.
- [x] **Krok 5:** commity: `feat(frontend): wysyłaj pliki porcjami ze wznawianiem`, `feat(frontend): konfiguruj i uruchamiaj zadania partii`.

### Task 12: lista zadań, postęp i powiadomienia (WF-11, WF-23, WF-26)

**Pliki:**
- Utwórz: `frontend/src/pages/jobs/JobsPage.tsx`, `frontend/src/pages/jobs/JobRow.tsx`, `frontend/src/notifications/useJobNotifications.ts` i testy

**Zachowanie:**
- Tabela z nagłówkami kolumn (`<th scope="col">`): plik, stan, postęp z przewidywanym czasem, utworzono, wygasa, akcje.
- Filtry stanu (zakładki „W toku”, „Do przeglądu”, „Gotowe”, „Wszystkie”), stronicowanie, grupowanie po partii („partia 1/3”).
- Odpytywanie co 3 s, gdy na stronie są zadania w toku. Pasek postępu z `aria-valuenow` i tekstem „42% · zostało ok. 3 min”.
- Powiadomienie przy przejściu w `do_przegladu`, `gotowe` albo `blad` (komunikat z odnośnikiem i region `aria-live`).
- Akcje:
  - „Przejrzyj” (Redaktor) albo „Podgląd” (Operator, tylko odczyt);
  - „Pobierz wynik” (zwykły odnośnik do `GET /result`, bez wczytywania do pamięci);
  - „Usuń wynik” z potwierdzeniem.

- [x] **Krok 1:** testy:
  - powiadomienie po zmianie stanu w kolejnej odpowiedzi;
  - odpytywanie zatrzymuje się bez zadań w toku;
  - operator nie widzi „Przejrzyj”;
  - usunięcie wyniku z potwierdzeniem;
  - axe.
- [x] **Krok 2:** → FAIL.
- [x] **Krok 3:** implementacja.
- [x] **Krok 4:** → PASS.
- [x] **Krok 5:** commity: `feat(frontend): pokazuj listę zadań z postępem`, `feat(frontend): powiadamiaj o zakończeniu przetwarzania`.

### Task 13: widok przeglądu — odtwarzacz, nakładka i oś czasu (WF-24, T-25)

**Pliki:**
- Utwórz: `frontend/src/pages/review/ReviewPage.tsx`, `frontend/src/pages/review/Player.tsx`, `frontend/src/pages/review/MaskOverlay.tsx`, `frontend/src/pages/review/Timeline.tsx`, `frontend/src/pages/review/geometry.ts`, `frontend/src/pages/review/useFrameClock.ts`, `frontend/src/pages/review/useBoxes.ts` i testy

**Zachowanie:**
- Przełącznik „Oryginał / Wynik” (Radix ToggleGroup, skrót `O` / `W`) zachowuje pozycję i stan odtwarzania.
  - „Wynik” odtwarza podgląd wyniku w aktualnej wersji.
  - Gdy podgląd jest nieaktualny albo jeszcze nie powstał, „Wynik” pokazuje podgląd oryginału z maskami rysowanymi pełnym kolorem Sygnał i informację „Podgląd wyniku jest odświeżany”.
  - „Oryginał” rysuje obrysy ścieżek z etykietami: zamaskowane w kolorze Sygnał, reporter zielony z napisem „Reporter”, wyłączone przerywane.
- Nakładka to `<canvas>` z `aria-hidden`. Tę samą informację podaje lista obiektów, a bieżąca klatka ma opis tekstowy dla czytnika („W tej klatce: 3 maski”).
- Sterowanie:
  - spacja odtwarza i zatrzymuje;
  - strzałki przesuwają o klatkę, z `Shift` o 1 s;
  - kod czasowy `gg:mm:ss:kk` i numer klatki;
  - wszystkie przyciski z etykietami.
- Oś czasu (szkic B):
  - pasy „Twarze”, „Tekst i tablice”, „Ręczne”, „Głos” (segmenty mówców postronnych) i „Wycięte słowa”, z blokami ścieżek w kolorach kategorii;
  - głowica odtwarzania;
  - kliknięcie przewija;
  - z klawiatury suwak (`role="slider"` z `aria-valuetext` w kodzie czasowym), a bloki są elementami listy obiektów, nie osobnymi celami fokusu.
- Ramki wczytywane oknami po 10 s wokół bieżącej pozycji (`GET /boxes`), z wyprzedzeniem następnego okna.

- [x] **Krok 1:** testy:
  - `geometry`: przeliczenie ramki dla `rotation` 0/90/180/270 i skali podglądu;
  - `useFrameClock`: czas → klatka dla zmiennego fps z `frames`;
  - T-25: widok pokazuje odtwarzacz z przełącznikiem, oś czasu z pięcioma pasami, listę obiektów i transkrypcję;
  - przełączenie zachowuje `currentTime`;
  - informacja o nieaktualnym podglądzie;
  - skróty klawiszowe;
  - axe.
- [x] **Krok 2:** → FAIL.
- [x] **Krok 3:** implementacja.
- [x] **Krok 4:** → PASS.
- [x] **Krok 5:** commity: `feat(frontend): odtwarzaj podgląd oryginału i wyniku z nakładką masek`, `feat(frontend): pokazuj oś czasu masek w kategoriach`.

### Task 14: widok przeglądu — obiekty, transkrypcja, korekty i decyzja (WF-25, WF-27, T-12)

**Pliki:**
- Utwórz: `frontend/src/pages/review/ObjectList.tsx`, `frontend/src/pages/review/Transcript.tsx`, `frontend/src/pages/review/ManualMaskTool.tsx`, `frontend/src/pages/review/RangeEditor.tsx`, `frontend/src/pages/review/DecisionBar.tsx`, `frontend/src/pages/review/useCorrections.ts` i testy

**Zachowanie:**
- **Lista obiektów:**
  - przełącznik maski przy każdym obiekcie z etykietą „Maska: Twarz 3”;
  - zakres czasu i oznaczenia „reporter”, „do sprawdzenia” (tekstem), „śledzenie w toku”, „błąd śledzenia”;
  - kliknięcie nazwy przewija do pierwszej klatki;
  - filtr kategorii i „tylko do sprawdzenia”.
- **Zakres czasu:** „Zmień zakres” otwiera edytor z polami kodu czasowego i przyciskami „Ustaw początek na bieżącej klatce” i „Ustaw koniec na bieżącej klatce”.
- **Ręczna maska:**
  - „Dodaj maskę ręcznie” zatrzymuje odtwarzanie i włącza rysowanie prostokąta myszą;
  - z klawiatury: strzałki przesuwają ramkę, `Shift` + strzałki zmieniają rozmiar, `Enter` zatwierdza, `Esc` anuluje (WCAG 2.1.1);
  - opcjonalna klatka końcowa („Śledź do: koniec materiału / wybrana chwila”).
- **Transkrypcja:**
  - akapity mówców z oznaczeniem „Reporter” albo „Rozmówca 1”;
  - słowo wycięte pokazane jako `[usunięto]` z typem danych (np. „nazwisko”) dla czytnika;
  - każde słowo jest przyciskiem przełączającym („Wytnij słowo «Kowalski»” / „Przywróć słowo”), słowa zmienione ręcznie mają znacznik;
  - nawigacja strzałkami w obrębie transkrypcji (roving tabindex), jeden przystanek tabulatora;
  - bieżące słowo podświetlone w czasie odtwarzania.
- **Korekty optymistyczne (TanStack Query `onMutate`)** z wycofaniem i komunikatem przy błędzie (np. 409 po zatwierdzeniu przez inną osobę).
- **Pasek decyzji:**
  - „Odrzuć” z potwierdzeniem („Odrzucone zadanie nie wygeneruje wyniku”);
  - „Zatwierdź i eksportuj” z potwierdzeniem, liczbą korekt i informacją „Po zatwierdzeniu oryginał zostaje w sejfie przez 3 dni, potem jest trwale usuwany”;
  - zatwierdzenie zablokowane z wyjaśnieniem, gdy trwa śledzenie;
  - po decyzji przejście do listy z komunikatem.
- Operator i zadania poza `do_przegladu`: widok tylko do odczytu, bez przełączników i paska decyzji (z informacją dlaczego).

- [x] **Krok 1:** testy:
  - T-12: wyłączenie maski, potem ręczna maska narysowana klawiaturą → zapytania API z właściwą treścią; przed zatwierdzeniem brak „Pobierz wynik”;
  - wycofanie korekty po 409;
  - transkrypcja: przełączenie słowa, roving tabindex, etykiety;
  - zatwierdzenie zablokowane przy śledzeniu;
  - widok tylko do odczytu dla operatora;
  - axe w trybie edycji i z otwartym oknem dialogowym.
- [x] **Krok 2:** → FAIL.
- [x] **Krok 3:** implementacja.
- [x] **Krok 4:** → PASS.
- [x] **Krok 5:** commity: `feat(frontend): wyłączaj maski i zmieniaj ich zakres na liście obiektów`, `feat(frontend): rysuj ręczne maski myszą i klawiaturą`, `feat(frontend): przywracaj i wycinaj słowa w transkrypcji`, `feat(frontend): zatwierdzaj i odrzucaj zadania`.

### Task 15: panel administratora i dziennik audytu (WF-03, WF-39, WF-42, WF-43, T-28)

**Pliki:**
- Utwórz: `frontend/src/pages/admin/UsersPage.tsx`, `frontend/src/pages/admin/RetentionPage.tsx`, `frontend/src/pages/admin/ReportersPage.tsx`, `frontend/src/pages/audit/AuditPage.tsx` i testy

**Zachowanie:**
- **Konta:**
  - tabela z rolą, stanem (aktywne, zablokowane do…, 2FA skonfigurowane);
  - „Dodaj konto” (login, rola) pokazuje hasło tymczasowe raz, z przyciskiem „Kopiuj” i ostrzeżeniem, że nie da się go wyświetlić ponownie;
  - zmiana roli, wyłączenie i włączenie konta, „Resetuj 2FA”, „Resetuj hasło” — każde z potwierdzeniem.
- **Retencja:** domyślna i maksymalna, wartość z jednostką (sekundy, minuty, godziny, dni), komunikat walidacji z backendu (T-27).
- **Reporterzy:**
  - lista (nazwa, liczba zdjęć, próbka głosu: tak/nie, utworzono);
  - „Dodaj profil”: nazwa, 3–10 zdjęć JPEG/PNG do 5 MB z miniaturami (`URL.createObjectURL`, zwalniane po wysłaniu), sprawdzenie liczby, typu i rozmiaru przed wysłaniem;
  - błąd 422 z numerem zdjęcia przy właściwej miniaturze;
  - usunięcie z potwierdzeniem.
  - Zdjęcia nie są nigdzie zapisywane przez przeglądarkę. Treść żądania budowana w pamięci jako base64 (format z M4).
- **Dziennik audytu** (Administrator i IOD):
  - tabela: czas, użytkownik (login), działanie (polska nazwa dla każdej wartości `Action`, a nieznana wartość wprost), obiekt, IP, szczegóły;
  - filtry działania, użytkownika i dat, stronicowanie;
  - tylko odczyt, bez żadnych akcji edycji (NF-15).

- [x] **Krok 1:** testy:
  - konto: hasło tymczasowe pokazane raz;
  - retencja: komunikat 422;
  - T-28 (część zdjęć): 2 zdjęcia blokują wysłanie z komunikatem, 3 zdjęcia wysyłają treść w base64, 422 z numerem zdjęcia przy miniaturze;
  - audyt: polskie nazwy działań, filtry w zapytaniu, brak akcji edycji;
  - IOD widzi tylko dziennik;
  - axe na każdej stronie.
- [x] **Krok 2:** → FAIL.
- [x] **Krok 3:** implementacja.
- [x] **Krok 4:** → PASS.
- [x] **Krok 5:** commity: `feat(frontend): zarządzaj kontami użytkowników`, `feat(frontend): ustawiaj retencję`, `feat(frontend): zakładaj i usuwaj profile reporterów`, `feat(frontend): przeglądaj dziennik audytu`.

### Task 16: testy całego procesu w przeglądarce (T-20, T-12, T-25, NF-09, NF-18)

**Pliki:**
- Utwórz: `frontend/playwright.config.ts`, `frontend/e2e/` (`fixtures.ts` z kontami i TOTP przez `otplib`, `keyboard-flow.spec.ts`, `axe.spec.ts`, `review-timing.spec.ts`), `frontend/e2e/README.md`
- Zmień: `frontend/package.json` (`npm run e2e`), `.github/workflows/*` (bez e2e: wymaga stosu i modeli; e2e jest częścią weryfikacji przed scaleniem)

**Scenariusze** (Chromium i Firefox, okno 1366×768, stos z `docker compose`, krótki materiał z twarzami z `velum_engine.testing`):
- `keyboard-flow`: logowanie z 2FA, nowe zadanie, wysłanie pliku, czekanie na przegląd, wyłączenie maski, ręczna maska, wycięcie słowa (gdy jest transkrypcja), zatwierdzenie, pobranie wyniku — wyłącznie klawiaturą (`page.keyboard`), bez `click` (T-20, T-12).
- `axe`: każdy ekran i każde okno dialogowe, bez naruszeń `critical` i `serious` (WCAG 2.1 AA, tagi `wcag2a`, `wcag2aa`, `wcag21a`, `wcag21aa`).
- `review-timing`: 50 operacji w widoku przeglądu (przełączenie trybu, przewinięcie, korekta), 95. percentyl czasu do aktualizacji widoku ≤ 1 s (NF-09).
- Sprawdzenie, że żaden tekst w interfejsie nie jest po angielsku: lista dozwolonych słów obcych (nazwy formatów, „Velum”) i wykrywanie typowych angielskich słów w `innerText`.

- [x] **Krok 1:** scenariusze.
- [x] **Krok 2:** uruchomienie na stosie, poprawki aż do zielonego wyniku.
- [x] **Krok 3:** commity: `test(frontend): sprawdzaj cały proces klawiaturą i audytem axe`, `test(frontend): mierz czas reakcji widoku przeglądu`.

### Task 17: dokumentacja

**Pliki:**
- Zmień: `README.md` (interfejs, pierwsze logowanie w przeglądarce, podglądy i ich miejsce w sejfie, uruchamianie e2e), `docs/licencje.md`
- Utwórz: `docs/decyzje/0001-podglad-przegladu.md` (render podglądów zamiast odtwarzania oryginału), `docs/decyzje/0002-sledzenie-recznej-maski.md` (VitTrack, śledzenie do przodu, zasada ostrożności)

- [x] **Krok 1:** dokumentacja.
- [x] **Krok 2:** commity: `docs: opisz interfejs i podglądy przeglądu`, `docs: zapisz decyzje o podglądzie i śledzeniu ręcznej maski`.

## Realizacja

### Zmiany względem planu

- **Model danych śledzenia.** Poza polami z Task 1 ścieżka ma `tracking_seen_at`: worker odnawia go w trakcie śledzenia, a watchdog (`tracking.mark_stale`) oznacza jako `blad` śledzenie bez znaku życia, np. po awarii workera. `first_frame` i `last_frame` mogą być puste: ścieżki z M4 nie mają ich zapisanych, więc zakres wylicza się przy pierwszym odczycie przeglądu, zamiast zerować go w migracji.
- **Kod workera w osobnych modułach:** śledzenie w `backend/app/tracking.py`, podglądy w `backend/app/previews.py`, zamiast rozbudowywać `processing.py`.
- **Komponenty bez Radix:** `Select` to natywny `<select>` (lepsza obsługa czytników ekranu i klawiatury przy krótkich listach). Filtry stanów na liście zadań to linki z parametrem w adresie, nie Radix Tabs, więc każdy filtr ma własny adres.
- **Powiadomienia o zakończeniu (WF-11)** działają w układzie aplikacji, na każdej stronie, a nie tylko na liście zadań.
- **Nowe zadanie:** retencja sprawdzana już w przeglądarce, z wartością i jednostką (minuty, godziny, dni). Pliki ponad limit partii (`MAX_FILES`) są pomijane z komunikatem, który je wymienia.
- **Przegląd:**
  - zegar klatek to czyste funkcje w `frameClock.ts` (wyszukiwanie binarne w czasach z `GET /frames`, tolerancja 0,5 ms, przy braku czasów liczba klatek na sekundę), a nie hook `useFrameClock`;
  - słowo wycięte jest pokazane swoim tekstem na ciemnym pasku, a nie jako „[usunięto]”, bo redaktor musi widzieć, co wycina. Dla czytnika ekranu przycisk ma etykietę „Przywróć słowo „…” (typ danych)”;
  - odtwarzacz informuje, gdy przeglądarka nie odtworzy podglądu, zamiast zostawić czarny ekran.
- **Drobne zmiany API dla interfejsu:**
  - `ReviewOut.corrections`, do okna zatwierdzenia;
  - `photo_count` i `created_at` na liście profili reporterów;
  - filtr `login` w dzienniku audytu, bo IOD nie ma dostępu do listy kont.
- **Okna ostrzegawcze** („Odrzucić zadanie?”, usunięcia, resety) mają rolę `alertdialog`.
- **Trasy** w osobnym module `src/routes.tsx`, wspólnym dla aplikacji i testów.
- **Testy e2e:**
  - zamiast `fixtures.ts` są `accounts.ts` (konta, TOTP, API), `helpers.ts` (klawiatura, axe, sprawdzanie języka) i `global-setup.ts` (konta wszystkich ról przez `app.cli create-admin` i API, jedno zadanie w przeglądzie);
  - materiał z twarzami tworzy `e2e/make_media.py` ze zdjęcia grupowego InsightFace (4 s, 1280×720, z dźwiękiem), bo `velum_engine.testing` nie daje gotowego pliku MP4 z dźwiękiem;
  - projekt „chromium” używa Google Chrome (`channel: 'chrome'`), bo Chromium z Playwright nie ma kodeka H.264;
  - Firefox z Playwright (Nightly 159) nie uruchamia się w macOS 27 („Could not find profile folder”), więc projekt „firefox” działa w obrazie `mcr.microsoft.com/playwright` w sieci kontenera `web` (opis w `e2e/README.md`, przygotowanie współdzielone przez `E2E_REUSE_SETUP=1`);
  - `axe.spec.ts` działa tylko w Chrome: Firefox Nightly zamyka proces strony w trakcie audytu axe, także przy samym `axe.run` bez Playwright i zależnie od treści strony. Reguły axe nie zależą od silnika przeglądarki.
- **Commity** nie odpowiadają dokładnie nazwom z planu: Task 13, 14 i 15 mają po jednym commicie zamiast dwóch albo czterech. Nazwy są opisowe, np. `feat(frontend): poprawiaj maski i transkrypcję oraz zatwierdzaj przegląd`.

### Weryfikacja (2026-12-09)

- `uv run pytest -q`: 681 testów zielonych; `ruff check` i `ruff format --check` bez błędów.
- `frontend`: `npm run lint` bez ostrzeżeń, `npm test` 118 testów zielonych (w tym axe w jsdom dla każdego ekranu), `npm run build` i `tsc -p tsconfig.e2e.json` bez błędów.
- Testy e2e na osobnym projekcie Compose (`velum-e2e`, nowy klucz główny tylko do testu, obrazy `:e2e`, przetwarzanie na CPU, ok. 2 min na materiał 4 s):
  - Chrome: 7 z 7 (`axe.spec.ts` 5 ekranów i okien dialogowych dla wszystkich ról, `keyboard-flow`, `review-timing`);
  - Firefox (obraz Playwright 1.65.2): `keyboard-flow` i `review-timing` zielone;
  - T-20 i T-12: logowanie z 2FA, nowe zadanie, wysłanie pliku, wyłączenie maski „Twarz 1”, ręczna maska narysowana klawiaturą, zatwierdzenie („Wprowadzone korekty: 2.”) i pobranie wyniku, wyłącznie klawiaturą w obu przeglądarkach;
  - NF-09: 95. percentyl czasu reakcji widoku przeglądu 31 ms w Chrome i Firefoksie; korekty z odpowiedzią serwera 37–52 ms (najwyżej 431 ms w pierwszym przebiegu na zimnym stosie);
  - żaden ekran nie zawiera angielskich słów z listy kontrolnej.
- Po weryfikacji stos `velum-e2e`, jego wolumeny, obrazy `:e2e` i dane testowe (`e2e/.auth`, `e2e/.media`) usunięte.

### Integracja z M5 (2026-12-13)

Gałąź M6 powstała przed scaleniem M5. Po scaleniu `main` z M5 (gałąź `feat/m6-interfejs-pelny`):

- **Migracja przeglądu ma numer `0007`** (`down_revision = "0006"`), bo `0006_speech_language_subtitles` z M5 jest już na `main`. Test migracji przeglądu cofa do `0006`.
- **Zapisy decyzji M6 mają numery 0004 i 0005** (`0004-podglad-przegladu.md`, `0005-sledzenie-recznej-maski.md`), bo 0001–0003 zajęło M5; dopisane do spisu w `docs/decyzje/README.md`, nagłówki „Konsekwencje” zmienione na „Skutki” zgodnie z formatem.
- **Konflikty:** `Word` ma oba nowe pola (`edited` z M6 i `probability` z M5), `SpeechSegment` w bazie ma język z M5 i odczyt słów przez `segment_words` z M6, modele pobierają tracker VitTrack w `fetch_vision` obok modeli mowy.
- **Dźwięk w podglądzie wyniku** (pkt 3 sekcji „Integracja z M5”): `SpeechAudioRedactor` w `velum_engine.preview` używa `plan_edit`, `decode_audio` i `apply` z M5, z tymi samymi ustawieniami i konwerterem głosu co render. Bez kategorii Głos albo bez zmian dźwięk zostaje bez zmian, a model zmiany głosu ładuje się tylko przy osobach postronnych. `preview.audio_processed` ma wartość `true`, więc informacja o braku zmian dźwięku znika.
- **Próbka głosu w profilu reportera** (pkt 4): opcjonalne pole przy zakładaniu profilu (pole `voice`) i okno „Dodaj / Zmień próbkę głosu” w tabeli (`PUT /api/reporters/{id}/voice`). Format i rozmiar (WAV, MP3, M4A, do 20 MB) sprawdza przeglądarka, długość i ilość mowy serwer; błąd próbki pojawia się przy jej polu.
- **Napisy i transkrypcja** (WF-22): `ResultOut.has_subtitles`, a na liście zadań odnośniki „Napisy SRT” i „Transkrypcja TXT” przy wyniku z mową.
- **Język segmentu** (WF-18): `SegmentOut.language`, pokazywany przy nazwie mówcy w transkrypcji.
- **Dziennik audytu:** polskie nazwy działań `result.subtitles_downloaded` i `reporter.voice_set`.
- **Poprawka po scaleniu:** `PUT /api/reporters/{id}/voice` z M5 zwracał `ReporterOut` bez pól `photo_count` i `created_at`, które M6 dodał jako wymagane (błąd 500); teraz zwraca pełny profil.

### Testy ręczne po integracji (2026-12-13)

Stos z pełnymi modelami, reportaż VOA (2:10, 1080p, MP4 i MP3), klip 20 s z twarzami, cztery role z 2FA.

- **Wszystkie scenariusze M6 i M5 działają:**
  - analiza, korekty redaktora (wyłączenie twarzy, ręczna maska, wycięcie i przywrócenie słowa) i odświeżenie podglądu (77 s);
  - zatwierdzenie, render, wynik z napisami SRT i TXT;
  - odrzucenie MP3 dla reportera bez próbki, sprawdzanie długości próbki (20 s → 422);
  - rozpoznanie reportera po głosie (głos w podglądzie i wyniku niezmieniony, wycięte słowa jako cisza);
  - uprawnienia operatora (403), wpisy audytu;
  - e2e 7/7 (Chromium, NF-09 p95 40 ms).
- **Poprawka śledzenia ręcznej maski:**
  - `frame_pts` liczył także pakiety, które dekoder odrzuca (lista edycji MP4, np. po cięciu bez przekodowania). Numery klatek trackera przesuwały się względem analizy, w klipie o 108 klatek.
  - Skutek: śledzenie od klatki 0 kończyło się błędem, a w innych klatkach tracker zaczynał na złym obrazie.
  - Teraz pakiety `is_discard` są pomijane. Na klipie IoU z automatyczną ścieżką twarzy wynosi 0,85 (wcześniej 0,19).

## Do rozważenia później

1. **Audyt axe w wydanym Firefoksie.** Awaria procesu strony dotyczy Firefoksa Nightly z Playwright. Warto sprawdzić widok przeglądu w wydanym Firefoksie (np. rozszerzeniem axe DevTools) i zgłosić błąd do Mozilli z minimalnym przykładem.
2. **Wycięte słowo w teście e2e.** Dźwięk podglądu wyniku ma już zmiany z M5; do `keyboard-flow` warto dodać sprawdzenie wyciętego słowa na materiale z mową (obecny materiał testowy nie ma mowy, więc ten krok jest pomijany). Przy kNN-VC na CPU odświeżenie podglądu z mową osób postronnych może trwać minuty; jeśli przeszkodzi to w przeglądzie, podgląd może używać lżejszej metody McAdamsa kosztem różnicy między podglądem a wynikiem.
3. **Testy e2e w CI.** Wymagają stosu z modelami i ok. 6 min. Można je uruchamiać nocą albo przed scaleniem na maszynie z GPU.
4. **Rozmiar paczki interfejsu.** Vite ostrzega o fragmencie powyżej 500 kB. Widoki administratora i przeglądu można ładować dopiero przy wejściu (`React.lazy`).
5. **Śledzenie ręcznej maski do tyłu.** Teraz redaktor rysuje maskę w pierwszej klatce z obiektem. Jeśli w praktyce będzie to uciążliwe, ten sam mechanizm co przy wydłużaniu zakresu może śledzić nową maskę także do tyłu.
6. **Rozjeżdżanie się VitTrack.** Na reportażu VOA (bez listy edycji) tracker zsuwa się z twarzy w ok. 1 s, a sam model daje IoU 0,04. Ograniczenie wzrostu ramki nie pomaga, bo ramka głównie się przesuwa. Można dodać przycisk „przerwij śledzenie od tej klatki” albo krótszy domyślny zakres śledzenia.
7. **Głośność piknięcia.** Piknięcie (`beep_dbfs=-12`) jest ok. 15 dB głośniejsze od mowy w reportażu. Warto obniżyć je do ok. -24 dBFS albo dopasować do głośności mowy wokół wyciętego słowa.
8. **Liczby jako dokument.** „900 ,000” (liczba wyborców) zostało zamaskowane jako `dokument`. Do sprawdzenia przy strojeniu rozpoznawania danych osobowych w tekście.
