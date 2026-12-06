"""Interfejsy modułów analizy obrazu (M4) i dźwięku (M5) oraz ich zastępcze implementacje."""

from typing import BinaryIO, Protocol

import numpy as np

from velum_engine.contract import JobConfig, MediaInfo, Progress, SpeechSegment, Track


class VideoAnalyzer(Protocol):
    def begin(self, info: MediaInfo, config: JobConfig) -> None: ...

    def process(self, index: int, rgb: np.ndarray) -> None:
        """Klatka ``index`` jako tablica ``H×W×3 uint8`` (RGB)."""

    def finish(self) -> list[Track]: ...


class AudioAnalyzer(Protocol):
    def analyze(
        self, source: BinaryIO, info: MediaInfo, config: JobConfig, progress: Progress
    ) -> list[SpeechSegment]: ...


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
        self, source: BinaryIO, info: MediaInfo, config: JobConfig, progress: Progress
    ) -> list[SpeechSegment]:
        self.calls += 1
        return []
