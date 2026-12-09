"""Dekodowanie ścieżki dźwiękowej do pamięci i wykrywanie mowy (bez plików tymczasowych)."""

from dataclasses import dataclass
from typing import BinaryIO

import av
import numpy as np

from velum_engine.audio.settings import SAMPLE_RATE


@dataclass(frozen=True)
class Turn:
    """Wypowiedź jednego mówcy (etykiety ``S1``, ``S2``, ... w kolejności pierwszej wypowiedzi)."""

    speaker: str
    start_ms: int
    end_ms: int


class AudioTooLong(ValueError):
    """Nagranie dłuższe niż limit podany w ``load_mono``."""


def load_mono(
    source: BinaryIO, rate: int = SAMPLE_RATE, max_seconds: float | None = None
) -> np.ndarray:
    """Pierwsza ścieżka dźwiękowa jako mono ``float32`` w ``[-1, 1]`` o częstotliwości ``rate``.

    Gdy ``max_seconds`` jest podane, dekodowanie przerywa się z ``AudioTooLong``, gdy nagranie
    jest dłuższe (nagłówek nie zawsze podaje czas)."""
    with av.open(source) as container:
        stream = container.streams.audio[0]
        resampler = av.AudioResampler(format="fltp", layout="mono", rate=rate)
        chunks: list[np.ndarray] = []
        samples = 0
        limit = None if max_seconds is None else int(max_seconds * rate)
        # Układ mono robi przeliczenie kanałów (suma z odpowiednimi wagami) w resamplerze.
        for frame in container.decode(stream):
            for converted in resampler.resample(frame):
                chunks.append(converted.to_ndarray()[0])
                samples += chunks[-1].shape[0]
            if limit is not None and samples > limit:
                raise AudioTooLong(f"Nagranie jest dłuższe niż {max_seconds:g} s")
        for converted in resampler.resample(None):
            chunks.append(converted.to_ndarray()[0])
    if not chunks:
        return np.zeros(0, np.float32)
    return np.clip(np.concatenate(chunks), -1.0, 1.0).astype(np.float32)


# Zakładka VAD dodawana z obu stron mowy (ms).
VAD_PAD_MS = 100
# Mowa poza turami krótsza od tego to zakładka VAD przy krawędzi tury, nie wypowiedź.
MIN_UNCOVERED_MS = 2 * VAD_PAD_MS


def speech_spans(mono: np.ndarray, rate: int) -> list[tuple[int, int]]:
    """Przedziały mowy w ms według Silero VAD z faster-whisper."""
    from faster_whisper.vad import VadOptions, get_speech_timestamps

    found = get_speech_timestamps(
        mono,
        VadOptions(min_silence_duration_ms=500, speech_pad_ms=VAD_PAD_MS),
        sampling_rate=rate,
    )
    return [(item["start"] * 1000 // rate, item["end"] * 1000 // rate) for item in found]


def uncovered(
    spans: list[tuple[int, int]], turns: list[Turn], min_ms: int = MIN_UNCOVERED_MS
) -> list[tuple[int, int]]:
    """Mowa poza turami mówców; zwraca tylko fragmenty dłuższe niż ``min_ms``.

    Próg jest mały (zakładki VAD), bo każda mowa poza turami jest traktowana jak osoba
    postronna i zmieniana (WF-21): krótkie „tak” też zdradza głos."""
    result: list[tuple[int, int]] = []
    for start, end in spans:
        cursor = start
        for turn in sorted(turns, key=lambda t: t.start_ms):
            if turn.end_ms <= cursor or turn.start_ms >= end:
                continue
            if turn.start_ms > cursor:
                result.append((cursor, turn.start_ms))
            cursor = max(cursor, turn.end_ms)
        if cursor < end:
            result.append((cursor, end))
    return [(a, b) for a, b in result if b - a > min_ms]
