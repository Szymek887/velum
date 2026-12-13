# M6: interfejs — plan implementacji

> **Dla agentów:** wymagany sub-skill: superpowers:subagent-driven-development (zalecany) lub superpowers:executing-plans. Kroki używają checkboxów (`- [ ]`) do śledzenia postępu.

**Cel:** pracownik redakcji obsługuje Velum wyłącznie przez przeglądarkę, po polsku i zgodnie z WCAG 2.1 AA. Operator loguje się z 2FA, wgrywa materiał, konfiguruje zadanie i śledzi postęp. Redaktor w widoku przeglądu porównuje oryginał z podglądem wyniku na osi czasu, poprawia maski i wycięcia, a potem zatwierdza albo odrzuca zadanie. Administrator zarządza kontami, retencją i profilami reporterów oraz przegląda dziennik audytu.

**Architektura:**
- **Frontend** (`frontend/`, istniejący szkielet React 19 + TypeScript + Vite) jest aplikacją jednostronicową serwowaną przez Caddy z `/srv`. Rozmawia wyłącznie z `/api` tej samej domeny. Sesja to ciasteczko `HttpOnly; SameSite=Strict` z M1, więc frontend nie przechowuje żadnego tokenu.
- **Warstwy frontendu:**
  - `src/api/`: typowany klient `fetch` z jednolitą obsługą błędów (komunikat `detail` z backendu, 401 → ekran logowania, 403 → komunikat o braku uprawnień);
  - `src/styles/tokens.css`: zmienne CSS (kolory, odstępy, promienie, typografia). **Cały wygląd wynika z tego jednego pliku i z komponentów bazowych**, więc zmiana kierunku graficznego nie wymaga zmian w ekranach;
  - `src/ui/`: komponenty bazowe na Radix UI (przyciski, pola, dialogi, karty, tabela, pasek postępu, odznaka statusu, komunikaty);
  - `src/features/<obszar>/`: ekrany (logowanie, zadania, przegląd, reporterzy, administracja);
  - `src/teksty.ts`: teksty interfejsu w jednym miejscu (NF-17), bez biblioteki i18n.
- **Stan serwera** przez TanStack Query: cache, ponawianie i odpytywanie postępu co 2 s, dopóki zadanie jest w `w_kolejce`, `analiza` albo `eksport`. Powiadomienie o zakończeniu (WF-11) to zmiana statusu wykryta odpytywaniem, nie WebSocket (WebSocket dochodzi w M8).
- **Backend: uzupełnienia pod przegląd** (nowe endpointy, bez zmian w istniejących):
  - odczyt wyników analizy (ścieżki masek i segmenty mowy po odszyfrowaniu);
  - odtwarzanie oryginału z obsługą `Range`, odszyfrowywane porcjami w pamięci;
  - korekty redaktora (włączenie i wyłączenie ścieżki, ręczna maska, przywrócenie słowa lub segmentu, wskazanie mówcy).
- **Podgląd wyniku przed zatwierdzeniem** powstaje w przeglądarce: odtwarzacz pokazuje oryginał, a na `<canvas>` nad nim rysowane są maski z bieżącej klatki. Wynik właściwy renderuje dopiero worker po zatwierdzeniu (WF-23).

**Tech stack:** React 19, TypeScript, Vite, React Router, TanStack Query, Radix UI (prymitywy bez stylów), CSS Modules + zmienne CSS, `qrcode` (kod QR dla TOTP generowany lokalnie), Vitest + Testing Library + `vitest-axe`, Playwright + `@axe-core/playwright` w teście całościowym.

**Specyfikacja:** dokumentacja wymagań zespołu (poza repo).
- **Wymagania:** WF-23, WF-24, WF-25, WF-27, WF-42, NF-09, NF-16, NF-17, NF-18; z wcześniejszych kamieni interfejs dla WF-01–04, WF-05–11, WF-17, WF-43.
- **Testy akceptacyjne:** T-12, T-20, T-25, T-28; T-02 (operator nie zatwierdza) także od strony interfejsu.
- **Wcześniejsze dokumenty:** roadmapa, plany M1–M4, plan i stan M5 (gałąź `feat/m5-audio`), sprawy „na później” z M3 (podgląd wyniku a audyt pobrań) i M5 (wybór mówcy, przywracanie wyciętych segmentów).

> **Do potwierdzenia ze specyfikacją przed Task 1.** Treść WF-24, WF-25, NF-09, NF-16, NF-18 oraz T-12, T-20, T-25, T-28 nie jest w repozytorium. Plan zakłada:
> - WF-24: korekty masek w przeglądzie;
> - WF-25: korekty transkrypcji i wycięć dźwięku;
> - NF-09: czas reakcji interfejsu;
> - NF-16: WCAG 2.1 AA;
> - NF-18: obsługiwane przeglądarki.
>
> Rozbieżności poprawić w tym akapicie i w zadaniach.

## Wygląd interfejsu

Velum to narzędzie robocze, używane codziennie przez kilka osób z redakcji przy materiale wrażliwym. Wygląd ma być **spokojny, czytelny i gęsty informacyjnie**, bez ozdobników. Najważniejszy ekran to widok przeglądu, a reszta ma zejść użytkownikowi z drogi.

### Układ ogólny

```
┌──────────────┬──────────────────────────────────────────────────────┐
│  VELUM       │  Zadania                       jan.k · redaktor  ⏻  │
│              ├──────────────────────────────────────────────────────┤
│ ▸ Zadania    │  [ Wszystkie | W toku | Do przeglądu | Gotowe ]      │
│   Nowe       │  ┌────────────────────────────────────────────────┐  │
│   zadanie    │  │ wywiad_rynek.mp4   Analiza  ████░░ 64%  ~3 min │  │
│   Reporterzy │  │ konferencja.mov    Do przeglądu       [Przejrzyj]│  │
│   Adminis-   │  │ sonda.mp3          Gotowe     [Pobierz] [Usuń] │  │
│   tracja     │  └────────────────────────────────────────────────┘  │
└──────────────┴──────────────────────────────────────────────────────┘
```

- Lewy pasek nawigacji. Pozycje zależą od roli: operator nie widzi administracji, IOD widzi tylko dziennik audytu.
- Górny pasek: nazwa ekranu, login i rola, wylogowanie, licznik do wygaśnięcia sesji.
- Status zadania to odznaka z tekstem i ikoną, nigdy sam kolor (WCAG 1.4.1).

### Widok przeglądu (najważniejszy)

```
┌──────────────────────────────────────────┬─────────────────────────┐
│                                          │ [Obiekty] [Transkrypcja]│
│     odtwarzacz: oryginał / podgląd       │ ☑ Twarz #3   00:12–00:41│
│     (maski rysowane na nakładce)         │ ☑ Tablica #1 00:20–00:22│
│                                          │ ☐ Twarz #5 (reporter)   │
│  ◀◀  ▶  ▶▶   00:23.4 / 04:10   [Oryginał]│ ⚠ Tekst #2 do sprawdzenia│
├──────────────────────────────────────────┴─────────────────────────┤
│ Oś   ▏twarze ▬▬▬▬   ▬▬▬▬▬▬▬▬     ▬▬                                │
│ czasu▏tekst      ▬        ▬▬                                       │
│      ▏mowa   [Reporter][Gość ▓bip▓ ][Reporter]                     │
├────────────────────────────────────────────────────────────────────┤
│                              [ Odrzuć ]   [ Zatwierdź i renderuj ] │
└────────────────────────────────────────────────────────────────────┘
```

- **Odtwarzacz** z przełącznikiem „Oryginał / Podgląd wyniku” (klawisz `M`) i sterowaniem z klawiatury: spacja, strzałki ±1 klatka, `Shift`+strzałki ±1 s.
- **Oś czasu** z pasami kategorii (twarze, tablice, tekst, mowa). Kliknięcie przewija odtwarzacz. Elementy wymagające decyzji (`needs_review`, niezrozumiałe słowa) mają osobne oznaczenie.
- **Panel boczny** z dwiema kartami:
  - obiekty: lista ścieżek z przełącznikiem maski i przejściem do pierwszego wystąpienia;
  - transkrypcja: słowa wycięte przekreślone z etykietą `[usunięto]`, przywracane kliknięciem; mówca wskazywany przy segmencie.
- **Zatwierdzenie i odrzucenie** z oknem potwierdzenia. Operator widzi przegląd tylko do odczytu, bez tych przycisków (T-02).

### Decyzje graficzne do podjęcia z zespołem (Task 0)

| # | Decyzja | Warianty | Propozycja |
|---|---|---|---|
| G1 | Kierunek wizualny | A „Redakcja” (jasny, papierowy, akcent granatowy); B „Montażownia” (ciemny jak program do montażu, akcent bursztynowy); C „Urząd” (neutralny szary, akcent zielony, bardzo oszczędny) | A dla całości, B jako opcja w widoku przeglądu |
| G2 | Motyw | tylko jasny; tylko ciemny; oba z przełącznikiem i `prefers-color-scheme` | oba (koszt to drugi zestaw zmiennych w `tokens.css`) |
| G3 | Kolor akcentu | dowolny, o ile kontrast tekstu ≥ 4,5:1, a elementów interfejsu ≥ 3:1 | granat |
| G4 | Gęstość | wygodna (wiersz 48 px) albo zwarta (36 px) | zwarta w listach, wygodna w formularzach |
| G5 | Układ przeglądu | panel boczny po prawej; transkrypcja pod odtwarzaczem | panel po prawej (szkic wyżej) |
| G6 | Kolory kategorii masek | po jednym kolorze na kategorię + wzór/ikona dla rozróżnienia bez koloru | twarz: fiolet, tablica: turkus, tekst: pomarańcz, ręcznie: róż, reporter: obrys przerywany |
| G7 | Krój pisma | systemowy; Inter lub IBM Plex Sans dołączony do obrazu (bez CDN, praca bez internetu) | systemowy na start, cyfry tabelaryczne w czasach |
| G8 | Ikony | Radix Icons; Lucide | Lucide (więcej ikon multimedialnych), licencja ISC w `docs/licencje.md` |

Zatwierdzone wartości trafiają do `frontend/src/styles/tokens.css` i do sekcji „Realizacja” tego planu.

## Decyzje zakresu i odstępstwa od specyfikacji

- **Odtwarzanie oryginału w przeglądzie** przez `GET /api/jobs/{id}/original` z nagłówkiem `Range`. Serwer odszyfrowuje tylko potrzebne porcje przez `Vault.original_reader` (M3 Task 5), więc jawna treść nie trafia na dysk. Endpoint jest dostępny dla redaktora i właściciela zadania w stanie `do_przegladu`.
  - **Audyt:** jeden wpis `original.viewed` na sesję przeglądu, zamiast wpisu dla każdego żądania `Range` (wcześniej sprawa otwarta w M3).
- **Kodeki w przeglądarce (ryzyko):** H.265 nie odtworzy się w Firefoksie, a we wszystkich przeglądarkach dopiero od niedawna. Do decyzji zespołu (D1):
  - (a) obsługujemy podgląd tylko w przeglądarkach z H.265 i pokazujemy komunikat w pozostałych;
  - (b) analiza zapisuje w sejfie zaszyfrowaną kopię podglądową H.264 480p (`write_blob("preview")`), usuwaną razem z oryginałem. To zmiana kodu workera z M3/M4.
  - Propozycja: (a) w M6, (b) w „Do rozważenia później”.
- **Podgląd wyniku liczony w przeglądarce** z ramek masek. Pikselizacja jest przybliżona (ten sam rozmiar bloku co w silniku). Bip i cisza są w podglądzie zaznaczone na osi czasu i wyciszane w odtwarzaczu, ale zmiana głosu (kNN-VC) nie jest słyszalna przed renderem. Interfejs mówi to wprost.
- **Korekty działają tylko w stanie `do_przegladu` i tylko dla redaktora.** Każda korekta ma wpis audytu bez treści (identyfikator ścieżki lub segmentu, rodzaj zmiany).
  - **Ręczna maska** to prostokąt na zakresie czasu, stały albo interpolowany między dwiema klatkami kluczowymi. Zapis jako `Track` z `category = recznie` i `source = redaktor`.
  - Zmiana słów modyfikuje `Word.redacted` w zaszyfrowanym `words_enc`. Render korzysta z istniejących pól, więc nie wymaga zmian silnika (sprawdzić w Task 8).
- **Odczyt analizy:** `GET /api/jobs/{id}/analysis` zwraca ścieżki z ramkami i segmenty ze słowami. Dla materiału do 30 min odpowiedź może mieć kilka MB; zaczynamy od całości z kompresją `gzip` w Caddy i mierzymy (ryzyko 3).
- **Próbka głosu w profilu reportera** wymaga M5 (`PUT /api/reporters/{id}/voice` na gałęzi `feat/m5-audio`). Formularz profilu ma tę część za flagą, włączaną po scaleniu M5. Do tego czasu wpis w „Realizacji”.
- **Wznawianie uploadu po odświeżeniu strony:** przeglądarka traci dostęp do pliku. Identyfikator uploadu, nazwa, rozmiar i data modyfikacji są w `sessionStorage`. Gdy użytkownik wskaże ten sam plik ponownie, wysyłanie rusza od przesunięcia podanego przez `GET /api/uploads/{id}`. Bez ponownego wskazania pliku wznowienie jest niemożliwe.

## Ograniczenia globalne

- **Język (NF-17):** `<html lang="pl">`, wszystkie teksty po polsku z `src/teksty.ts`, daty i czasy w strefie `Europe/Warsaw` przez `Intl`.
- **Dostępność (NF-16, WCAG 2.1 AA):**
  - pełna obsługa klawiaturą z widocznym fokusem i odnośnikiem „Przejdź do treści”;
  - kontrast tekstu ≥ 4,5:1, a elementów interfejsu ≥ 3:1;
  - informacja nigdy nie jest przekazywana samym kolorem;
  - komunikaty o postępie i błędach w regionach `aria-live`;
  - etykiety we wszystkich polach;
  - poprawny układ przy powiększeniu 200% i szerokości 320 px (wyjątek: oś czasu przewijana poziomo);
  - `prefers-reduced-motion` respektowane.
- **Każdy ekran ma test `axe` bez naruszeń** w Vitest i w Playwright.
- **Bezpieczeństwo:**
  - żadnych zasobów z zewnętrznych CDN (praca bez internetu, brak wycieku adresów);
  - sekret TOTP i kod QR tylko w pamięci, nigdy w `localStorage`;
  - nazwy plików materiału nie trafiają do logów konsoli ani do adresów URL;
  - Content-Security-Policy w Caddy bez `unsafe-inline` dla skryptów.
- **Role:** operator, redaktor, admin, iod. Interfejs ukrywa niedostępne akcje, ale o uprawnieniach rozstrzyga backend; każdy 403 jest obsłużony komunikatem.
- **Jakość:** `npm run lint` (oxlint), `npm run build` (`tsc -b`) i `npm test` bez błędów, w backendzie `ruff check` i `ruff format --check`. Małe commity w formacie Conventional Commits na gałęzi `feat/m6-interfejs`.

## Przegląd ryzyk

1. **Rozjazd masek z obrazem w podglądzie.** `<video>` podaje czas z dokładnością zależną od przeglądarki, a ramki są przypisane do numerów klatek. Klatkę liczymy z `requestVideoFrameCallback` (`mediaTime`), z zapasem `currentTime` tam, gdzie go brak. Testy na materiale ze zmienną liczbą klatek na sekundę (M3, ryzyko 2).
2. **H.265 i MOV w przeglądarce** (D1 wyżej). Test ręczny w Chrome, Edge i Firefoksie w Task 14, wynik w „Realizacji”.
3. **Rozmiar odpowiedzi analizy** dla 30 min materiału z wieloma osobami. Pomiar w Task 6; jeśli przekracza 20 MB, ramki będą wczytywane oknami czasowymi.
4. **Wygaśnięcie sesji w trakcie przeglądu albo uploadu** (NF-11). Niezapisane korekty nie istnieją, bo każda korekta jest zapisywana od razu. Upload po ponownym zalogowaniu wznawia się od przesunięcia z serwera.
5. **Nadpisanie korekt przez dwóch redaktorów naraz.** Każda korekta to osobne żądanie na jeden obiekt, a zatwierdzenie blokuje wiersz zadania (M3). Widok odświeża analizę po każdej korekcie i po błędzie 409.

---

### Task 0: kierunek graficzny i makiety

**Pliki:** zmień `docs/plans/2026-12-13-m6-interfejs.md` (sekcja „Realizacja”).

- [ ] **Krok 1:** makiety kierunków A, B i C: ekran listy zadań i widok przeglądu na tych samych danych.
- [ ] **Krok 2:** decyzje G1–G8 z zespołem; zapis w „Realizacji”.
- [ ] **Krok 3:** decyzja D1 (kodeki w podglądzie).

### Task 1: fundament frontendu

**Pliki:**
- Zmień: `frontend/package.json`, `frontend/vite.config.ts` (proxy `/api` → `http://localhost:8000` w trybie dev), `frontend/index.html` (`lang="pl"`), `frontend/src/main.tsx`, `frontend/src/App.tsx`
- Utwórz: `frontend/src/api/client.ts`, `frontend/src/api/types.ts`, `frontend/src/teksty.ts`, `frontend/src/styles/tokens.css`, `frontend/src/styles/global.css`, `frontend/src/router.tsx`, `frontend/src/test/axe.ts`

- [ ] **Krok 1:** zależności: `react-router`, `@tanstack/react-query`, `@radix-ui/react-*` (według potrzeb), `lucide-react`, `qrcode`; dev: `vitest-axe`, `@playwright/test`, `@axe-core/playwright`.
- [ ] **Krok 2:** testy klienta API:
  - `apiFetch` wysyła `credentials: 'same-origin'`;
  - błąd 4xx zamienia `detail` (tekst albo lista błędów Pydantic) na `ApiError` z polskim komunikatem;
  - 401 wywołuje zdarzenie wylogowania.
- [ ] **Krok 3:** implementacja klienta i typów odpowiadających `JobOut`, `BatchOut`, `ReporterOut` i odpowiedziom `auth`.
- [ ] **Krok 4:** `tokens.css` z kierunku z Task 0, `global.css` (reset, fokus, `prefers-reduced-motion`), szkielet tras z pustymi ekranami.
- [ ] **Krok 5:** pomocnik `expectNoAxeViolations(container)` i test, że `App` go spełnia.

### Task 2: komponenty bazowe

**Pliki:** utwórz `frontend/src/ui/` (`Button`, `TextField`, `Select`, `Checkbox`, `Switch`, `Dialog`, `ConfirmDialog`, `Toast`, `StatusBadge`, `ProgressBar`, `DataTable`, `EmptyState`, `Layout`, `SkipLink`) z testami obok.

- [ ] **Krok 1:** testy:
  - każdy komponent przechodzi `axe`;
  - `TextField` łączy etykietę i błąd przez `aria-describedby`;
  - `Dialog` zatrzymuje fokus i wraca do przycisku po zamknięciu;
  - `StatusBadge` ma tekst dla każdego `JobStatus`;
  - `ProgressBar` ma `role="progressbar"` z `aria-valuenow`.
- [ ] **Krok 2:** implementacja na Radix UI, style wyłącznie ze zmiennych `tokens.css`.
- [ ] **Krok 3:** strona `/_ui` (tylko w trybie dev) ze wszystkimi komponentami w obu motywach, do oceny wyglądu.

### Task 3: logowanie, 2FA i pierwsze logowanie

**Pliki:** utwórz `frontend/src/features/auth/` (`LoginPage`, `TotpStep`, `PasswordChangeStep`, `TotpSetupStep`, `AuthProvider`, `RequireRole`) z testami.

- [ ] **Krok 1:** testy z atrapą API:
  - `next: "totp"` prowadzi do kodu;
  - `next: "password"` prowadzi do zmiany hasła, a potem do konfiguracji TOTP z kodem QR i potwierdzeniem;
  - zły kod pokazuje komunikat z backendu, a blokada konta pokazuje czas odblokowania;
  - po wylogowaniu i po 401 widać ekran logowania z informacją „Sesja wygasła”.
- [ ] **Krok 2:** implementacja na endpointach `/api/auth/*`. Kod QR rysowany lokalnie z `otpauth_uri`; obok sekret do przepisania z przyciskiem kopiowania.
- [ ] **Krok 3:** `RequireRole` i nawigacja zależna od roli; test, że operator nie widzi administracji.

### Task 4: nowe zadanie i upload porcjami

**Pliki:** utwórz `frontend/src/features/jobs/new/` (`NewJobPage`, `FilePicker`, `JobConfigForm`, `uploader.ts`) z testami.

- [ ] **Krok 1:** testy `uploader.ts`:
  - wysyła porcje od przesunięcia z serwera;
  - po błędzie sieci ponawia z wykładniczym odstępem;
  - po 409 odczytuje stan i wznawia od nowego przesunięcia;
  - anulowanie wysyła `DELETE`;
  - stan trafia do `sessionStorage` bez nazwy pliku w kluczu.
- [ ] **Krok 2:** testy formularza:
  - limit 10 plików;
  - dla samych MP3 dostępna tylko kategoria Głos, a reporter musi mieć próbkę głosu (WF-09);
  - retencja w zakresie od 5 s do wartości z `/api/settings/retention`;
  - błąd dla jednego pliku z `BatchOut` widać przy tym pliku, a pozostałe zadania powstają.
- [ ] **Krok 3:** implementacja. Przeciąganie plików i zwykły wybór; postęp każdego pliku z `aria-live`; ostrzeżenie z rozdz. 12, gdy reporter może być w kadrze z drugą osobą (M5).

### Task 5: lista zadań i postęp

**Pliki:** utwórz `frontend/src/features/jobs/list/` (`JobsPage`, `JobRow`, `useJobsPolling.ts`) z testami.

- [ ] **Krok 1:** testy:
  - filtry statusu i stronicowanie na parametrach `/api/jobs`;
  - odpytywanie co 2 s tylko przy zadaniach w toku i zatrzymane na niewidocznej karcie;
  - przejście `analiza → do_przegladu` daje komunikat (WF-11) w `aria-live`;
  - przyciski „Pobierz” i „Usuń wynik” tylko przy wyniku, usunięcie z potwierdzeniem;
  - partia pokazana jako grupa.
- [ ] **Krok 2:** implementacja; postęp i przewidywany czas (`eta_s`) w formie „ok. 3 min”.

### Task 6: backend — odczyt analizy

**Pliki:**
- Utwórz: `backend/app/api/review.py`, `backend/tests/api/test_review_read.py`
- Zmień: `backend/app/main.py`

- [ ] **Krok 1:** testy:
  - `GET /api/jobs/{id}/analysis` zwraca ścieżki (id, kategoria, ramki, `enabled`, `needs_review`, `is_reporter`, `source`) i segmenty ze słowami;
  - tylko w `do_przegladu`, w innym stanie 409;
  - operator widzi tylko swoje zadania, admin i iod dostają 403;
  - po wygaśnięciu (klucz zniszczony) 404;
  - wpis audytu bez treści.
- [ ] **Krok 2:** implementacja na `analysis_store.load_tracks` i `load_segments`; pomiar rozmiaru odpowiedzi dla syntetycznych 30 min z 20 ścieżkami (ryzyko 3).

### Task 7: backend — odtwarzanie oryginału

**Pliki:** zmień `backend/app/api/review.py`; utwórz `backend/tests/api/test_review_original.py`.

- [ ] **Krok 1:** testy:
  - `Range: bytes=a-b` daje 206 z właściwymi bajtami i `Content-Range`;
  - brak `Range` daje 200;
  - zakres poza plikiem daje 416;
  - `Content-Type` według kontenera;
  - `Cache-Control: no-store`;
  - jeden wpis audytu na sesję przeglądu;
  - nic nie zostaje w `data_dir` ani w katalogu tymczasowym.
- [ ] **Krok 2:** implementacja strumieniowa na `original_reader` z `seek`.

### Task 8: backend — korekty redaktora

**Pliki:** zmień `backend/app/api/review.py` i `backend/app/analysis_store.py`; utwórz `backend/tests/api/test_review_corrections.py`.

- [ ] **Krok 1:** testy:
  - `PATCH /tracks/{id}` (`enabled`);
  - `POST /tracks` (ręczna maska: zakres klatek, prostokąt, opcjonalnie druga klatka kluczowa) i `DELETE` tylko dla ręcznych;
  - `PATCH /segments/{id}/words/{index}` (`redacted`);
  - `PATCH /segments/{id}` (`is_reporter`, wybór mówcy z M5);
  - tylko redaktor (operator dostaje 403, T-02), tylko w `do_przegladu`;
  - walidacja prostokąta w granicach kadru;
  - audyt każdej korekty.
- [ ] **Krok 2:** implementacja z przeszyfrowaniem zmienionych `frames_enc` i `words_enc` kluczem zadania.
- [ ] **Krok 3:** test, że render po korektach maskuje ręczną ścieżkę, pomija wyłączoną i nie wycina przywróconego słowa.

### Task 9: widok przeglądu — odtwarzacz i oś czasu

**Pliki:** utwórz `frontend/src/features/review/` (`ReviewPage`, `Player`, `MaskOverlay`, `Timeline`, `useFrameClock.ts`, `maskGeometry.ts`) z testami.

- [ ] **Krok 1:** testy `maskGeometry`: powiększenie o 15% i przycięcie do kadru jak w silniku; interpolacja ręcznej maski; skalowanie do rozmiaru odtwarzacza.
- [ ] **Krok 2:** testy komponentów:
  - przełącznik oryginał/podgląd (`M`);
  - skróty klawiszowe;
  - kliknięcie elementu osi czasu przewija odtwarzacz;
  - elementy `needs_review` mają tekstową etykietę;
  - oś czasu dostępna z klawiatury (lista elementów z czasami).
- [ ] **Krok 3:** implementacja z `requestVideoFrameCallback` i nakładką `<canvas>`; dla MP3 sam pasek dźwięku i oś czasu.

### Task 10: widok przeglądu — korekty, zatwierdzenie i odrzucenie

**Pliki:** utwórz w `frontend/src/features/review/`: `ObjectsPanel`, `TranscriptPanel`, `ManualMaskTool`, `ReviewActions`, z testami.

- [ ] **Krok 1:** testy:
  - przełącznik maski wysyła `PATCH` i odświeża podgląd;
  - rysowanie ręcznej maski myszą i z klawiatury (pola liczbowe jako alternatywa);
  - przywrócenie słowa i segmentu;
  - wskazanie mówcy;
  - zatwierdzenie i odrzucenie z potwierdzeniem przechodzą do listy;
  - operator nie widzi akcji;
  - 409 przeładowuje stan.
- [ ] **Krok 2:** implementacja.

### Task 11: profile reporterów

**Pliki:** utwórz `frontend/src/features/reporters/` (`ReportersPage`, `ReporterForm`) z testami.

- [ ] **Krok 1:** testy:
  - lista z informacją o próbce głosu;
  - formularz: nazwa, do 10 zdjęć JPEG/PNG po 5 MB z podglądem i komunikatem backendu przy złym zdjęciu;
  - usuwanie z potwierdzeniem;
  - zdjęcia nie trafiają do `localStorage` ani `sessionStorage`.
- [ ] **Krok 2:** implementacja; część z próbką głosu za flagą do czasu scalenia M5.

### Task 12: panel administratora

**Pliki:** utwórz `frontend/src/features/admin/` (`UsersPage`, `UserForm`, `RetentionPage`, `AuditPage`) z testami.

- [ ] **Krok 1:** testy:
  - zakładanie konta pokazuje hasło tymczasowe raz;
  - zmiana roli i dezaktywacja przez `PATCH`;
  - reset 2FA i hasła z potwierdzeniem;
  - ustawienie retencji;
  - dziennik audytu z filtrami i stronicowaniem;
  - iod widzi tylko dziennik.
- [ ] **Krok 2:** implementacja.

### Task 13: dostępność i język

**Pliki:** zmień według wyników; utwórz `docs/dostepnosc.md`.

- [ ] **Krok 1:** przegląd ręczny każdego ekranu: tylko klawiatura, NVDA w Firefoksie, powiększenie 200%, szerokość 320 px, tryb dużego kontrastu systemu.
- [ ] **Krok 2:** poprawki; lista kryteriów WCAG 2.1 AA ze statusem i uzasadnieniem wyjątków w `docs/dostepnosc.md`.
- [ ] **Krok 3:** przegląd tekstów (jednolite słownictwo: „zadanie”, „partia”, „maska”, „wycięcie”, „przegląd”).

### Task 14: wdrożenie i weryfikacja na działającym stosie

**Pliki:**
- Zmień: `deploy/Caddyfile` (CSP, `encode gzip` dla `/api/jobs/*/analysis`), `deploy/web.Dockerfile`, `README.md`, `docs/licencje.md`, `.github/workflows/*` (testy frontendu i Playwright)
- Utwórz: `frontend/e2e/`

- [ ] **Krok 1:** Playwright na `docker compose up`:
  - logowanie z TOTP (sekret z konta testowego);
  - upload krótkiego MP4, analiza, przegląd, wyłączenie maski, dodanie ręcznej, zatwierdzenie, pobranie wyniku;
  - operator bez przycisku zatwierdzenia i z 403 z API;
  - `axe` na każdym ekranie.
- [ ] **Krok 2:** ręcznie w Chrome, Edge i Firefoksie (NF-18): odtwarzanie H.264 i H.265, MOV, MP3 (ryzyko 2).
- [ ] **Krok 3:** T-12, T-20, T-25, T-28 według specyfikacji, z wynikami w „Realizacji”.
- [ ] **Krok 4:** sekcje „Realizacja” i „Do rozważenia później”.

## Realizacja

### Decyzje z Task 0 (2026-12-13)

Makiety trzech kierunków (A, B, C) na tym samym widoku przeglądu zostały pokazane zespołowi; wybrano kierunek **A „Redakcja”**. Pozostałe decyzje przyjęto zgodnie z propozycjami z tabeli:

| # | Decyzja |
|---|---|
| G1 | Kierunek A „Redakcja”: jasne, papierowe tło `#F6F5F1`, powierzchnie białe, tekst `#1C2230`, akcent granatowy `#1F3A68` |
| G2 | Oba motywy: jasny domyślny i ciemny (paleta z kierunku B) według `prefers-color-scheme` albo przełącznika w górnym pasku |
| G3 | Akcent granatowy `#1F3A68` (kontrast z białym 11,6:1) |
| G4 | Zwarta gęstość w listach i tabelach, wygodna w formularzach |
| G5 | Panel boczny po prawej stronie odtwarzacza, oś czasu pod spodem |
| G6 | Twarz `#6B4FBB`, tablica `#0E7471`, tekst `#B45309`, ręcznie `#B8326B`, mowa osób postronnych `#475569`; reporter jako obrys przerywany; elementy do sprawdzenia kreskowane |
| G7 | Krój systemowy (`system-ui`, `Segoe UI`, `Roboto`), cyfry tabelaryczne w czasach; bez czcionek z CDN |
| G8 | Ikony Lucide (`lucide-react`, licencja ISC) |
| D1 | Wariant (a): podgląd tylko w przeglądarce, która odtwarza kodek materiału; w pozostałych komunikat z nazwą kodeka. Kopia podglądowa H.264 w „Do rozważenia później” |

### Zmiany względem planu

- Testy backendu leżą płasko w `backend/tests/` (konwencja repozytorium), nie w `backend/tests/api/`.
- **G6, oznaczenia:** maska wyłączona ma obrys przerywany (na obrazie) i kreskowanie (na osi czasu); element „do sprawdzenia” ma ikonę ostrzeżenia i tekst „do sprawdzenia”, a reporter tekstową etykietę „reporter”. Powód: stan wyłączenia maski jest w przeglądzie ważniejszy niż reporter, a tekst nie zależy od rozróżniania wzorów.
- **Pliki z planu Task 9** (`MaskOverlay`, `useFrameClock`) powstały. Dodatkowo `analysisModel.ts` (etykiety „Twarz #1”, przedziały, wycięcia dźwięku), `useCorrections.ts` i `manualMask.ts`, żeby logikę testować bez komponentów.
- **Podgląd wycięć dźwięku** liczy te same przedziały co render M5 (`redacted_spans`): słowa `redacted` każdego mówcy, także reportera, oraz całe wypowiedzi osób postronnych bez słów. Pierwsza wersja pomijała wypowiedzi reportera; błąd wyszedł przy porównaniu z kodem M5 i ma test. Margines `pad_ms` render dodaje sam, podgląd go pomija.
- **Próbka głosu reportera:** M5 trafiło na `main` w trakcie M6, więc zamiast „flagi do czasu scalenia” jest pełna obsługa: pole przy zakładaniu profilu i dodanie lub wymiana próbki w tabeli profili.
- **Napisy SRT i transkrypcja TXT (M5):** łącza na liście zadań. Backend podaje w wyniku zadania pole `has_subtitles`, żeby łącze nie prowadziło do 404, gdy wynik nie ma mowy.
- **CSP:** `script-src 'self'` bez wyjątków, ale `style-src` dopuszcza style wbudowane, bo okna dialogowe Radix (`react-remove-scroll`) wstawiają element `<style>` blokujący przewijanie. Style nie wykonują kodu.
- **Wspólne komponenty:** przełącznik stron (`Pager`) i pole okresu (`PeriodField`) wydzielone z listy zadań i formularza zadania, użyte też w panelu administratora.
- **Serwer deweloperski** kieruje `/api` do stosu Dockera (https://localhost) i lokalnie podmienia nagłówek `Origin`, bo backend przyjmuje żądania zmieniające stan tylko z adresu publicznego.

### Weryfikacja

| Co | Wynik |
|---|---|
| Testy frontendu (Vitest + Testing Library + axe w jsdom) | 105 testów w 14 plikach, wszystkie przechodzą |
| Testy w Chromium (Playwright) | 7 testów: logowanie z 2FA, klawiatura (łącze „Przejdź do treści”, skróty odtwarzacza, karty), brak materiału; axe z kontrastem dla listy zadań i przeglądu w motywie jasnym i ciemnym, bez naruszeń |
| Testy backendu po scaleniu `main` (M5) | 835 przechodzi, 42 pominięte (testy wymagające modeli), `ruff check` i `ruff format --check` bez uwag |
| Rozmiar odpowiedzi analizy | 19,6 MB JSON dla 30 min materiału (25 kl./s) z 20 ścieżkami obecnymi przez całe nagranie, czyli przypadku skrajnego (test `test_response_size_for_long_material`), poniżej progu 20 MB z ryzyka 3; Caddy kompresuje odpowiedzi JSON (gzip, zstd) |
| Nagłówki Caddy | `caddy validate` poprawny; na zbudowanej aplikacji sprawdzone CSP, `nosniff`, `no-referrer`, `Cache-Control` (`immutable` dla `/assets`, `no-cache` dla stron), gzip dla JS i przekierowanie ścieżek SPA do `index.html` |
| Licencje frontendu | wszystkie zależności produkcyjne MIT albo ISC (`docs/licencje.md`) |

### Do sprawdzenia ręcznie przed zamknięciem M6

- Kierunek obrotu masek na nagraniu z telefonu (metadane `rotation` 90 i 270). Geometria i jej testy przyjmują konwencję FFmpeg (obrót przeciwny do ruchu wskazówek zegara); trzeba to potwierdzić na prawdziwym pliku w Chrome.
- Odtwarzanie H.265 i MOV w Chrome, Edge i Firefoksie (D1).
- Przegląd z czytnikiem ekranu (NVDA, VoiceOver) i przy powiększeniu 400% (`docs/dostepnosc.md`).

### Uwagi z procesu

- Jeden z wcześniejszych pushy M6 trafił na gałąź z nieprzechodzącym testem: polecenia sprawdzające były połączone `;` zamiast `&&`, więc push nie zależał od wyniku testów. Błąd poprawiono w następnym commicie; od tej pory push idzie w jednym łańcuchu `&&` po lint, testach i budowie, a pełny zestaw testów backendu jest uruchamiany z `pipefail`.
- Po scaleniu `main` jeden test M6 (render z korektami) wymagał modelu zmiany głosu M5, którego nie ma w środowisku testów. Test sprawdza obraz, więc zadanie w nim obejmuje tylko kategorię Twarze.

## Do rozważenia później

- Zaszyfrowana kopia podglądowa H.264 (D1 b), jeśli podgląd H.265 okaże się niewystarczający.
- Podgląd zmiany głosu przed renderem (krótki render próbny segmentu na żądanie).
- WebSocket zamiast odpytywania (razem z M8).
- Wykrywanie aktywnego mówcy (M5, pkt 14) zamiast ręcznego wskazania.
- Przywrócenie całej wypowiedzi osoby postronnej bez odczytanych słów (M5 wycina ją w całości). Dziś jedyna droga to oznaczenie jej jako wypowiedzi reportera, co wyłącza też zmianę głosu; potrzebna osobna flaga w API.
- Ramki masek wczytywane oknami czasowymi, jeśli materiały dłuższe niż 30 min z wieloma osobami przekroczą 20 MB odpowiedzi.
- Większe cele dotykowe elementów osi czasu (WCAG 2.2, 2.5.8).
