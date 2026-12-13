"""Zmiana głosu osób postronnych (WF-21): protokół oraz konwertery McAdamsa i kNN-VC."""

import random
import secrets
import threading
from pathlib import Path
from typing import Any, Protocol

import numpy as np
from scipy.linalg import solve_toeplitz
from scipy.signal import lfilter

from velum_engine.audio.settings import SAMPLE_RATE, AudioSettings
from velum_engine.models import KNNVC_REPO_DIR, knnvc_targets, torch_home, torch_hub_dir

# McAdams: ramki 20 ms z zakładką 50%, LPC rzędu 20, kąt bieguna φ zamieniany na φ^α.
FRAME = SAMPLE_RATE * 20 // 1000
HOP = FRAME // 2
LPC_ORDER = 20
ALPHA_RANGE = (0.75, 0.90)

# kNN-VC: liczba najbliższych cech głosu docelowego uśrednianych dla każdej ramki WavLM
# i najkrótszy sygnał, który przyjmuje WavLM (400 próbek), z zapasem.
KNNVC_TOPK = 4
KNNVC_MIN_SAMPLES = SAMPLE_RATE // 10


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


def _load_knnvc(settings: AudioSettings) -> Any:
    """Wczytuje kNN-VC z kopii repozytorium i wag w ``models_dir/torch`` (bez sieci)."""
    import torch

    with torch_hub_dir(settings.models_dir):
        return torch.hub.load(
            str(torch_home(settings.models_dir) / KNNVC_REPO_DIR),
            "knn_vc",
            source="local",
            pretrained=True,
            prematched=True,
            device=settings.device,
        )


class KnnVcConverter:
    """kNN-VC: cechy WavLM zamieniane na średnią z ``topk`` najbliższych cech głosu docelowego.

    Głos docelowy dla mówcy jest losowany z puli ``knnvc_targets`` (``secrets.SystemRandom``)
    przy pierwszym ``convert`` i trzymany do końca życia konwertera, czyli renderu. Mówcy dostają
    różne głosy, dopóki starcza puli. Przedział jest przetwarzany w całości (renderer dzieli
    długie przedziały na kawałki do 30 s).
    """

    def __init__(
        self,
        settings: AudioSettings,
        model: Any | None = None,
        rng: random.Random | None = None,
    ) -> None:
        self._settings = settings
        # Parametr ``model`` pozwala testom podstawić atrapę zamiast ładować WavLM i HiFi-GAN.
        self._model = model
        self._rng = rng or secrets.SystemRandom()
        self._lock = threading.Lock()
        self._assigned: dict[str, Path] = {}
        self._features: dict[Path, Any] = {}

    def _target(self, speaker: str) -> Any:
        """Cechy głosu docelowego mówcy (wczytywane z dysku przy pierwszym użyciu)."""
        import torch

        with self._lock:
            if speaker not in self._assigned:
                pool = knnvc_targets(self._settings.models_dir)
                if not pool:
                    raise FileNotFoundError("Brak głosów docelowych kNN-VC (models fetch)")
                taken = set(self._assigned.values())
                free = [path for path in pool if path not in taken] or pool
                self._assigned[speaker] = self._rng.choice(free)
            path = self._assigned[speaker]
            if path not in self._features:
                self._features[path] = torch.load(path, map_location="cpu", weights_only=True)
            return self._features[path]

    def convert(self, mono16k: np.ndarray, speaker: str) -> np.ndarray:
        import torch

        x = np.ascontiguousarray(mono16k, np.float32)
        n = len(x)
        if n == 0:
            return np.zeros(0, np.float32)
        target = self._target(speaker)
        with self._lock:
            if self._model is None:
                self._model = _load_knnvc(self._settings)
        padded = np.pad(x, (0, max(0, KNNVC_MIN_SAMPLES - n)))
        with torch.inference_mode():
            query = self._model.get_features(torch.from_numpy(padded)[None])
            # Głośność ustawiamy sami (wejście bywa ciche albo krótsze niż okno pomiaru LUFS).
            wave = self._model.match(query, target, topk=KNNVC_TOPK, tgt_loudness_db=None)
        out = np.asarray(wave.detach().cpu().numpy(), np.float32).reshape(-1)
        out = np.pad(out, (0, max(0, n - len(out))))[:n]
        return _match_level(out, x)


def _match_level(out: np.ndarray, reference: np.ndarray) -> np.ndarray:
    """Skaluje ``out`` do poziomu RMS ``reference`` (bez przesterowania)."""
    rms = float(np.sqrt(np.mean(out.astype(np.float64) ** 2)))
    if rms < 1e-9:
        return out
    gain = float(np.sqrt(np.mean(reference.astype(np.float64) ** 2))) / rms
    peak = float(np.abs(out).max()) * gain
    if peak > 0.99:
        gain *= 0.99 / peak
    return (out * gain).astype(np.float32)


def make_converter(settings: AudioSettings) -> VoiceConverter:
    """Konwerter według ``settings.voice_method`` (``knnvc`` albo ``mcadams``)."""
    if settings.voice_method == "knnvc":
        return KnnVcConverter(settings)
    if settings.voice_method == "mcadams":
        return McAdamsConverter(settings)
    raise ValueError(f"Nieznana metoda zmiany głosu: {settings.voice_method}")
