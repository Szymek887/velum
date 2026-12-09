# 0001. Podgląd przeglądu jako osobne pliki zamiast odtwarzania oryginału

- **Data:** 2026-12-09
- **Kamień milowy:** M6 (widok przeglądu, WF-24, NF-09, NF-18)
- **Stan:** przyjęta

## Kontekst

Redaktor przegląda wynik anonimizacji w przeglądarce: ogląda oryginał z nałożonymi maskami i to, jak będzie wyglądał wynik. Specyfikacja nie przesądza, co dokładnie odtwarza odtwarzacz.

Odtwarzanie oryginału wprost ma trzy wady:

- oryginał bywa w H.265 albo w kontenerze MOV, których Firefox nie odtwarza, a NF-18 wymaga Chrome, Edge i Firefoksa;
- materiał 4K jest za ciężki do płynnego przewijania przez sieć redakcji;
- oryginał leży w sejfie zaszyfrowany i nie może trafić na dysk w postaci jawnej (rozdz. 7.2).

## Decyzja

Analiza tworzy **podgląd oryginału**, a po każdej serii korekt worker renderuje **podgląd wyniku**. Oba pliki:

- mają najwyżej 1280 px dłuższego boku, obraz H.264 (`veryfast`, `crf=26`, klatka kluczowa co 2 s) i dźwięk AAC;
- zachowują numery klatek i znaczniki czasu oryginału, więc ramki ścieżek pasują do obu plików po przeskalowaniu, a `GET /api/jobs/{id}/frames` podaje czasy klatek dla zmiennej liczby klatek na sekundę;
- są zapisywane wprost do sejfu (`SealedWriter`, szyfrowanie porcjami po 1 MiB) i odtwarzane przez API z obsługą `Range`, bez pamięci podręcznej przeglądarki (`Cache-Control: private, no-store`).

Podgląd wyniku ma wersję (`preview_version`). Każda korekta zwiększa wersję i zleca render z opóźnieniem 3 s, więc seria szybkich korekt daje jeden render. Worker pomija nieaktualne zlecenia i odrzuca wynik, który zdążył się zestarzeć.

Dopóki podgląd wyniku nie odpowiada bieżącym korektom, odtwarzacz w widoku „Wynik” pokazuje podgląd oryginału z maskami dorysowanymi na `<canvas>` (powiększonymi o 15% jak w renderze) i informację, że podgląd jest odświeżany. Widok „Oryginał” zawsze rysuje obrysy ścieżek z etykietami.

## Konsekwencje

- Odtwarzanie działa w każdej wspieranej przeglądarce, niezależnie od formatu oryginału. Chromium z Playwright nie ma kodeka H.264, dlatego testy e2e używają Google Chrome.
- Sejf zajmuje więcej miejsca (dwa dodatkowe pliki na zadanie). Podglądy podlegają tej samej retencji i crypto-shreddingowi co oryginał.
- Render podglądu wyniku kosztuje czas procesora po każdej serii korekt. Nakładka na oryginale pokazuje skutek korekty od razu, więc redaktor nie czeka na render (NF-09: 95. percentyl odświeżenia widoku poniżej 1 s w testach e2e).
- Dźwięk podglądu wyniku przechodzi przez protokół `AudioRedactor`. W M6 tylko przekodowuje, a wycinanie słów i zmianę głosu podłączy M5; do tego czasu interfejs informuje, że podgląd nie zawiera zmian dźwięku.
