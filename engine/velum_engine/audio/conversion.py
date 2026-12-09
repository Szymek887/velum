"""Zmiana głosu osób postronnych (WF-21): protokół oraz konwertery McAdamsa i kNN-VC."""

import random
import secrets
from typing import Protocol

import numpy as np
from scipy.linalg import solve_toeplitz
from scipy.signal import lfilter

from velum_engine.audio.settings import SAMPLE_RATE, AudioSettings

# McAdams: ramki 20 ms z zakładką 50%, LPC rzędu 20, kąt bieguna φ zamieniany na φ^α.
FRAME = SAMPLE_RATE * 20 // 1000
HOP = FRAME // 2
LPC_ORDER = 20
ALPHA_RANGE = (0.75, 0.90)


class VoiceConverter(Protocol):
    def convert(self, mono16k: np.ndarray, speaker: str) -> np.ndarray:
        """Zmienia głos w sygnale mono 16 kHz (``float32``); zwraca dźwięk 16 kHz o tej samej
        długości (z dokładnością do 10 ms). ``speaker`` to etykieta mówcy z diaryzacji, więc ten
        sam mówca dostaje ten sam głos zastępczy w całym nagraniu."""
        ...


def _lpc(frame: np.ndarray) -> np.ndarray | None:
    """Współczynniki ``A(z) = 1 + a1 z^-1 + ...`` z autokorelacji; ``None`` dla ciszy."""
    corr = np.correlate(frame, frame, "full")[len(frame) - 1 : len(frame) + LPC_ORDER]
    if corr[0] < 1e-9:
        return None
    corr[0] *= 1.0 + 1e-6  # drobna regularyzacja: macierz Toeplitza dobrze uwarunkowana
    try:
        a = solve_toeplitz(corr[:LPC_ORDER], -corr[1 : LPC_ORDER + 1])
    except np.linalg.LinAlgError:
        return None
    return np.concatenate([[1.0], a])


def _warp(a: np.ndarray, alpha: float) -> np.ndarray:
    """Przesuwa kąty biegunów zespolonych ``A(z)``: ``φ`` na ``φ^α`` (``0 < φ < π``)."""
    poles = np.roots(a)
    moved = poles.copy()
    for i, pole in enumerate(poles):
        angle = np.angle(pole)
        if abs(pole.imag) < 1e-9:
            continue  # bieguny rzeczywiste zostają
        sign = 1.0 if angle > 0 else -1.0
        moved[i] = abs(pole) * np.exp(1j * sign * abs(angle) ** alpha)
    return np.real(np.poly(moved))


class McAdamsConverter:
    """Anonimizacja McAdamsa: formanty (bieguny LPC) przesunięte o współczynnik ``α``.

    ``α`` jest losowany dla każdego mówcy osobno (``secrets.SystemRandom``), więc nie da się
    go odgadnąć; ten sam mówca ma ten sam ``α`` w całym renderze.
    """

    def __init__(self, settings: AudioSettings, rng: random.Random | None = None) -> None:
        self._rng = rng or secrets.SystemRandom()
        self._alpha: dict[str, float] = {}

    def alpha(self, speaker: str) -> float:
        if speaker not in self._alpha:
            self._alpha[speaker] = self._rng.uniform(*ALPHA_RANGE)
        return self._alpha[speaker]

    def convert(self, mono16k: np.ndarray, speaker: str) -> np.ndarray:
        alpha = self.alpha(speaker)
        x = np.asarray(mono16k, np.float64)
        n = len(x)
        if n == 0:
            return np.zeros(0, np.float32)
        window = np.hanning(FRAME + 1)[:FRAME]  # okresowe okno Hanna: suma zakładek równa 1
        padded = np.concatenate([np.zeros(HOP), x, np.zeros(FRAME)])
        out = np.zeros(len(padded))
        for start in range(0, len(padded) - FRAME + 1, HOP):
            frame = padded[start : start + FRAME] * window
            a = _lpc(frame)
            if a is None:
                continue
            residual = lfilter(a, [1.0], frame)
            out[start : start + FRAME] += lfilter([1.0], _warp(a, alpha), residual)
        return out[HOP : HOP + n].astype(np.float32)


def make_converter(settings: AudioSettings) -> VoiceConverter:
    """Konwerter według ``settings.voice_method`` (``knnvc`` albo ``mcadams``)."""
    if settings.voice_method == "mcadams":
        return McAdamsConverter(settings)
    raise ValueError(f"Nieznana metoda zmiany głosu: {settings.voice_method}")
