# Testy całego procesu (Playwright)

Testy działają na prawdziwym stosie z `docker compose`, z modelami i workerem, w Google Chrome i Firefoksie (okno 1366×768). Nie są częścią CI, bo wymagają stosu i modeli; uruchamia się je przed scaleniem kamienia milowego.

| Plik | Co sprawdza |
|---|---|
| `keyboard-flow.spec.ts` | T-20, T-12: logowanie z 2FA, nowe zadanie, wysłanie pliku, przegląd z wyłączeniem maski i ręczną maską, zatwierdzenie i pobranie wyniku, wyłącznie klawiaturą |
| `axe.spec.ts` (tylko Chrome) | każdy ekran i okno dialogowe bez naruszeń WCAG 2.1 AA „critical” i „serious” (axe) oraz bez angielskich słów w interfejsie |
| `review-timing.spec.ts` | NF-09: 50 operacji w widoku przeglądu, 95. percentyl czasu do odświeżenia widoku ≤ 1 s |

## Uruchomienie

Najlepiej na osobnym projekcie Compose, żeby nie mieszać danych testowych z lokalnymi:

```bash
# z katalogu głównego repozytorium
docker compose -p velum-e2e up -d --build

cd frontend
npx playwright install firefox        # raz; projekt „chromium” używa zainstalowanego Google Chrome
E2E_COMPOSE="-p velum-e2e" npm run e2e
npm run e2e -- --project chromium axe # jeden plik w jednej przeglądarce

docker compose -p velum-e2e down -v   # z katalogu głównego: usunięcie stosu i danych testowych
```

Zmienne środowiskowe:

- `E2E_BASE_URL`: adres aplikacji (domyślnie `https://localhost`; certyfikat wewnętrznego CA Caddy jest akceptowany);
- `E2E_COMPOSE`: dodatkowe argumenty `docker compose` do założenia konta administratora (np. `-p velum-e2e -f docker-compose.yml -f inny.yml`);
- `E2E_REUSE_SETUP=1`: pominięcie przygotowania i użycie kont oraz zadania z poprzedniego uruchomienia (`e2e/.auth/`), np. przy powtarzaniu jednego pliku; sesje wygasają po 30 min bez aktywności;
- `E2E_CHROME_CHANNEL`: kanał przeglądarki projektu „chromium” (domyślnie `chrome`; Chromium z Playwright nie odtwarza H.264).

## Przygotowanie (`global-setup.ts`)

Przed testami skrypt:

1. czeka na `GET /api/health/ready`;
2. tworzy materiał z twarzami (`make_media.py`: zdjęcie grupowe InsightFace przesuwane w kadrze) w `e2e/.media/`;
3. zakłada administratora przez `app.cli create-admin`, a przez API konta operatora, redaktora i IOD z unikalnymi loginami; każde przechodzi pierwsze logowanie (zmiana hasła, 2FA);
4. wysyła jedno zadanie i czeka, aż trafi do przeglądu (na CPU ok. 2 min).

Konta, sekrety 2FA i sesje leżą w `e2e/.auth/` (poza repozytorium). Serwer nie przyjmuje dwa razy kodu z tego samego 30-sekundowego kroku, więc kolejne logowanie tego samego konta czeka na następny krok.

Firefox z Playwright (Nightly 159) zamyka proces strony w trakcie audytu axe, także przy samym `axe.run` bez Playwright, więc `axe.spec.ts` działa tylko w Chrome. Reguły axe nie zależą od silnika przeglądarki.

## Firefox w kontenerze

Gdy Firefox z Playwright nie uruchamia się w systemie (np. „Could not find profile folder” w nowszym macOS), projekt „firefox” można uruchomić w obrazie Playwright, w sieci kontenera `web`, więc `https://localhost` trafia do Caddy jak z hosta. Najpierw przygotowanie na hoście (dowolny test w Chrome), potem:

```bash
docker run --rm --network container:velum-e2e-web-1 -e E2E_REUSE_SETUP=1 \
  -v "$PWD":/work -w /work mcr.microsoft.com/playwright:v1.65.2-noble \
  npx playwright test --project firefox
```
