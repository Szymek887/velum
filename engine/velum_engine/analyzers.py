"""Interfejsy modułów analizy obrazu (M4) i dźwięku (M5) oraz ich zastępcze implementacje."""

from typing import BinaryIO, Protocol

import numpy as np

from velum_engine.contract import (
    NO_VISUAL,
    JobConfig,
    MediaInfo,
    Progress,
    SpeechSegment,
    Track,
    VisualContext,
)


class VideoAnalyzer(Protocol):
    """Analiza obrazu klatka po klatce. Postęp i znak życia raportuje pipeline po każdej
    klatce, więc ``process`` nie może trwać dłużej niż kilkadziesiąt sekund (NF-19)."""

    def begin(self, info: MediaInfo, config: JobConfig) -> None: ...

    def process(self, index: int, rgb: np.ndarray) -> None:
        """Klatka ``index`` jako tablica ``H×W×3 uint8`` (RGB)."""

    def finish(self) -> list[Track]: ...


class AudioAnalyzer(Protocol):
    def analyze(
        self,
        source: BinaryIO,
        info: MediaInfo,
        config: JobConfig,
        progress: Progress,
        visual: VisualContext = NO_VISUAL,
    ) -> list[SpeechSegment]:
        """Analiza mowy całego materiału.

        ``progress`` przyjmuje postęp tego etapu od 0 do 1 (pipeline przelicza go na postęp
        całej analizy). Trzeba go wywoływać regularnie, co najmniej raz na kilkadziesiąt
        sekund, także gdy wartość się nie zmienia: każde wywołanie odnawia znak życia
        zadania, a zadanie bez znaku życia przez ``VELUM_JOB_STALE_S`` (domyślnie 300 s)
        watchdog uznaje za przerwane i zleca od nowa (NF-19).

        ``visual`` niesie ścieżki z analizy obrazu i czasy klatek; dla materiału bez obrazu
        albo bez analizy obrazu jest pusty.
        """
        ...


class NullVideoAnalyzer:
    """Analizator bez detektorów (M3): niczego nie wykrywa, tylko liczy klatki."""

    def __init__(self) -> None:
        self.frames_seen = 0

    def begin(self, info: MediaInfo, config: JobConfig) -> None:
        self.frames_seen = 0

    def process(self, index: int, rgb: np.ndarray) -> None:
        self.frames_seen += 1

    def finish(self) -> list[Track]:
        return []


class NullAudioAnalyzer:
    """Analizator mowy bez modeli (M3): niczego nie wykrywa."""

    def __init__(self) -> None:
        self.calls = 0

    def analyze(
        self,
        source: BinaryIO,
        info: MediaInfo,
        config: JobConfig,
        progress: Progress,
        visual: VisualContext = NO_VISUAL,
    ) -> list[SpeechSegment]:
        self.calls += 1
        return []
