# 0001. Modele i odstępstwa analizy obrazu (M4)

## Kontekst

Specyfikacja zakłada PaddleOCR, detektor tablic rejestracyjnych oraz rozpoznanie osób modelem do twarzy. Zespół nie ma GPU, serwer działa bez internetu, a projekt jest niekomercyjny (studia). Plan M4 zapisał odstępstwa, ale katalog `docs/decyzje/` nie istniał.

## Decyzja

- **RapidOCR zamiast PaddleOCR z PaddlePaddle.** RapidOCR uruchamia te same modele PP-OCR na onnxruntime, który i tak jest w silniku. Unikamy ciężkiej zależności PaddlePaddle (Apache-2.0 w obu przypadkach).
- **Tablice rejestracyjne: `yolo-v9-s-608-license-plate-end2end` z `open-image-models`.** Próg 0,15 (zasada ostrożności): tablica po kompresji H.264 dostaje ok. 0,23. Nadmiarową maskę redaktor wyłączy na podglądzie.
- **Krok analizy `VELUM_VISION_STRIDE`.** Analizowana jest co N-ta klatka (domyślnie 1, czyli każda, zgodnie z WF-12). Większa wartość to kompromis na CPU, a luki wypełnia śledzenie ByteTrack.
- **Modele InsightFace `buffalo_l` (SCRFD-10G, ArcFace R50) mimo licencji niekomercyjnej.** Projekt jest studencki i niekomercyjny. Przed wdrożeniem komercyjnym wymiana modeli albo licencja od InsightFace (patrz `docs/licencje.md`).
- **Podział ścieżki twarzy przy zmianie osoby.** ByteTrack może zachować numer ścieżki, gdy dwie osoby się mijają. Ścieżka jest dzielona, gdy nowy wektor twarzy ma z ostatnimi wektorami ścieżki podobieństwo poniżej 0,35 (ta sama osoba przy rozmyciu ruchem ma ok. 0,5, różne osoby najwyżej 0,21), żeby jedna ścieżka nigdy nie mieszała reportera z osobą postronną.

## Skutki

- Wszystkie modele wizji działają na onnxruntime i CPU; wariant GPU poza zakresem M4.
- Licencja wag InsightFace blokuje użycie komercyjne bez wymiany modeli.
- Próg tablic zwiększa liczbę fałszywych masek; do oceny na zbiorze klienta w M9.
