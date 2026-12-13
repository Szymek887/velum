# 0003. Wersja dokumentacji, do której odnoszą się identyfikatory wymagań

## Kontekst

Plany M4 i M5 cytują numerację wymagań (np. WF-12, WF-18, NF-13, rozdz. 12) z nowszej wersji dokumentacji niż 1.0. W wersji 1.0 ta sama funkcja ma inny numer (np. WF-12 z planów to w wersji 1.0 WF-11). Plan M4 nazywa ryzyka rozdz. 11, roadmapa rozdz. 12. Specyfikacja leży poza repozytorium.

## Decyzja

Identyfikatory wymagań i numery rozdziałów w planach (`docs/plans/`), zapisach decyzji, komentarzach i testach odnoszą się do **nowszej wersji dokumentacji niż 1.0, tej, z której pochodzi numeracja planów M4 i M5** (WF-12 to analiza każdej klatki, WF-18 język segmentu, WF-19 rozpoznanie reportera, WF-20 dane osobowe w mowie, WF-21 zmiana głosu). Przy powołaniu się na wersję 1.0 podajemy to wprost. Dokładny numer nowszej wersji należy dopisać tutaj po sprawdzeniu w pliku specyfikacji (otwarta sprawa zespołu).

## Skutki

- Czytelnik porównujący plany z wersją 1.0 dokumentacji musi uwzględnić przesunięcie numeracji.
- Nowe zapisy decyzji używają tej samej numeracji co plany M4 i M5, żeby nie mieszać dwóch układów.
