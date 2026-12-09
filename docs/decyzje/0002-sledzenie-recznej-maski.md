# 0002. Śledzenie ręcznej maski trackerem VitTrack

- **Data:** 2026-12-09
- **Kamień milowy:** M6 (korekty redaktora, WF-25, T-12)
- **Stan:** przyjęta

## Kontekst

WF-25 pozwala redaktorowi dodać maskę, której nie wykryła analiza (np. tatuaż, dokument na biurku), i zmienić zakres czasu istniejącej maski. Obiekt zwykle się porusza, więc prostokąt narysowany na jednej klatce musi podążać za nim w kolejnych. Ręczne zaznaczanie każdej klatki jest niewykonalne, a nietrafiona maska odsłania dane osobowe.

## Decyzja

- Redaktor rysuje prostokąt na zatrzymanej klatce (myszą albo klawiaturą) i wybiera, do kiedy śledzić obiekt: do końca materiału albo do wskazanej chwili.
- Worker śledzi obiekt **do przodu** od tej klatki trackerem **VitTrack** (OpenCV Zoo, `TrackerVit`, Apache-2.0) na klatkach zmniejszonych do 640 px dłuższego boku. Ramki wracają do układu oryginału.
- **Zasada ostrożności:** gdy wynik trackera spada poniżej 0,3, maska zostaje w ostatnim pewnym położeniu. Po 0,5 s niepewnego wyniku obiekt uznaje się za zgubiony i ścieżka się kończy.
- **Wydłużenie zakresu** istniejącej maski śledzi obiekt od skrajnej ramki do nowej granicy: do przodu od ostatniej albo do tyłu od pierwszej (klatki dekodowane odcinkami po 2 s w odwrotnej kolejności). Tu maska trwa do nowej granicy także po zgubieniu obiektu, bo redaktor wprost zażądał zakrycia tego zakresu.
- Ścieżka ma kategorię `recznie` i źródło `redaktor`. Do końca śledzenia ma stan `w_toku`, maskuje już klatkę początkową, a zatwierdzenie zadania jest zablokowane (409 „Poczekaj na zakończenie śledzenia ręcznych masek”). Watchdog oznacza przerwane śledzenie jako `blad`.
- Śledzenie do tyłu przy nowej masce nie jest potrzebne: redaktor rysuje ją w pierwszej klatce, w której obiekt jest widoczny.

## Rozważane możliwości

- **Interpolacja między klatkami kluczowymi** zaznaczonymi przez redaktora: przewidywalna, ale wymaga wielu zaznaczeń przy szybkim ruchu i łatwo o lukę.
- **Klasyczne trackery OpenCV (CSRT, KCF):** nie wymagają modelu, ale gorzej znoszą zmianę skali i zasłonięcie, i nie dają wiarygodnej miary pewności.
- **Maska statyczna** (ten sam prostokąt przez cały zakres): najprostsza, ale nie nadąża za ruchomym obiektem.

VitTrack daje miarę pewności (`getTrackingScore`), na której opiera się zasada ostrożności, działa na CPU w czasie zbliżonym do odtwarzania i ma licencję zgodną z NF-23.

## Konsekwencje

- Wynik zależy od trackera: przy szybkim ruchu albo zasłonięciu maska może zatrzymać się w miejscu. Redaktor widzi to w podglądzie i może dodać kolejną maskę albo zmienić zakres.
- Model (`object_tracking_vittrack_2023sep.onnx`) jest pobierany razem z pozostałymi przy budowie obrazu (`docs/licencje.md`).
- Śledzenie odbywa się w workerze, poza zapytaniem HTTP; interfejs odpytuje stan co 3 s i pokazuje „śledzenie w toku”.
