# Dostępność interfejsu Velum (M6)

Cel: WCAG 2.1 na poziomie AA dla wszystkich widoków aplikacji. Ten dokument opisuje, jak cel jest realizowany, jak go sprawdzamy i jakie ograniczenia są znane.

## Jak sprawdzamy

| Sposób | Zakres | Gdzie |
|---|---|---|
| axe-core (reguły `wcag2a`, `wcag2aa`, `wcag21a`, `wcag21aa`) | każdy widok, także z otwartymi oknami i formularzami | testy `*.test.tsx`, pomocnik `frontend/src/test/axe.ts` |
| Kontrast kolorów | wszystkie pary tekst/tło i elementy interfejsu z `tokens.css`, w motywie jasnym i ciemnym | obliczony ręcznie przy wyborze palety (Task 0); axe w jsdom nie liczy kontrastu, więc ta reguła jest tam wyłączona |
| Testy klawiatury i nazw dostępnych | wyszukiwanie elementów po roli i nazwie (Testing Library), skróty klawiszowe, fokus w oknach | testy komponentów |
| Przegląd ręczny (**jeszcze niewykonany**) | czytnik ekranu (NVDA + Firefox, VoiceOver + Safari), powiększenie 200% i 400%, tryb wysokiego kontrastu Windows | do zrobienia przed wydaniem; wynik trafi do planu M6, sekcja „Realizacja” |

## Zasady w kodzie

**Struktura i nawigacja**
- `lang="pl"`, jeden `h1` na stronę (`PageHeader`), punkty orientacyjne: menu główne (`nav`), treść (`main#tresc`).
- Pierwszy element na stronie to łącze „Przejdź do treści”.
- Tabele mają podpis (`caption`) i nagłówki kolumn (`scope="col"`). Szeroka tabela przewija się w regionie, do którego można przejść klawiszem Tab.

**Fokus**
- Widoczny pierścień fokusu (`:focus-visible`, 3 px, kolor akcentu) na każdym elemencie interaktywnym. Ukryte pole wyboru pliku pokazuje fokus na swojej etykiecie (`:focus-within`).
- Okna dialogowe (Radix) zatrzymują fokus w środku. Po zamknięciu fokus wraca do elementu, który je otworzył, także gdy okno otwarto bez przycisku-wyzwalacza (`useReturnFocus`).
- W potwierdzeniu nieodwracalnej akcji fokus startuje na „Anuluj”.

**Nazwy i opisy**
- Pola mają etykiety. Podpowiedzi i błędy są powiązane przez `aria-describedby`.
- Przyciski z samą ikoną mają nazwę tekstową. Powtarzalne akcje w tabelach mają w nazwie obiekt (np. „Usuń profil Anna Nowak”), dopisany ukrytym tekstem.
- Ikony są dekoracyjne (`aria-hidden`). Stan nigdy nie jest przekazywany samym kolorem: status zadania to ikona i tekst, obiekt „do sprawdzenia” ma etykietę tekstową, wyłączona maska ma linię przerywaną i tekst „maska wyłączona”, a wycięte słowo jest przekreślone i ma stan `aria-pressed`.

**Komunikaty**
- Powiadomienia trafiają do regionów `role="status"` (informacje) i `role="alert"` (błędy).
- Postęp wysyłki i analizy to `role="progressbar"` z opisem słownym (`aria-valuetext`, np. „64% · ok. 3 min”).
- Odpytywanie listy zadań ogłasza tylko zmiany stanu, nie każdą aktualizację procentów.

**Ruch i czas**
- `prefers-reduced-motion` wyłącza animacje i przejścia.
- Licznik sesji pokazuje czas do wylogowania. Wygaśnięcie sesji nie gubi pracy: każda korekta w przeglądzie zapisuje się od razu, a wysyłka pliku wznawia się po ponownym zalogowaniu.

## Widok przeglądu

To najtrudniejszy widok, bo jego podstawą jest obraz i oś czasu.

- **Odtwarzacz z klawiatury:**

  | Klawisz | Działanie |
  |---|---|
  | spacja | odtwórz / pauza |
  | ← / → | klatka wstecz / naprzód |
  | Shift + ← / → | sekunda wstecz / naprzód |
  | M | przełącz oryginał / podgląd wyniku |

  Skróty są opisane pod odtwarzaczem. Nie działają w polach formularza, na liście kart, w oknach dialogowych, a spacja także na przyciskach i łączach, żeby nie przejmować ich zachowania.
- **Oś czasu** to listy przycisków z nazwą obiektu, zakresem czasu i stanem (np. „Twarz #2, 0:04,8–0:08,0, do sprawdzenia”). Kliknięcie lub Enter przewija odtwarzacz do tego miejsca.
- **Panel „Obiekty”** to ta sama informacja w postaci listy z przełącznikami „Maskuj …”. Panel „Transkrypcja” podaje słowa z danymi osobowymi z dopiskiem „(dane osobowe: …)” dla czytnika.
- **Ręczna maska** ma alternatywę dla myszy: pola liczbowe X, Y, szerokość, wysokość i zakres czasu z przyciskami „Bieżący czas”.
- **Nakładka `<canvas>`** z obrysami jest ukryta przed czytnikiem (`aria-hidden`). Te same informacje są w panelu obiektów.

## Znane ograniczenia

- Elementy osi czasu dla bardzo krótkich wystąpień mają kilka pikseli szerokości (kryterium 2.5.8 z WCAG 2.2, poza zakresem 2.1 AA). Ta sama akcja jest dostępna z pełnowymiarowej listy w panelu obiektów.
- Kliknięcie w puste miejsce ścieżki osi czasu (przewinięcie do dowolnego momentu) działa tylko myszą. Z klawiatury służą do tego skróty odtwarzacza i elementy osi.
- Podgląd wyniku nie odtwarza zmiany głosu (jest słyszalna dopiero w wyniku). Interfejs mówi to wprost pod odtwarzaczem.
- Materiał H.265 nie odtworzy się w przeglądarce bez obsługi HEVC (decyzja D1). Interfejs pokazuje wtedy komunikat z nazwą kodeka; oś czasu, lista obiektów i transkrypcja działają dalej.
