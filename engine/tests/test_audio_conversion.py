import random
import secrets

import numpy as np
from scipy.signal import lfilter, welch

from velum_engine.audio.conversion import McAdamsConverter
from velum_engine.audio.settings import SAMPLE_RATE, AudioSettings

TEXT_1 = "Dzień dobry, nazywam się Anna i dzisiaj opowiem państwu o naszym projekcie badawczym."
GOSIA = "pl_PL-gosia-medium"


def formant_signal(seconds: float = 2.0) -> np.ndarray:
    """Szereg impulsów krtaniowych (120 Hz) przez cztery rezonatory (formanty samogłosek)."""
    n = int(seconds * SAMPLE_RATE)
    source = np.zeros(n)
    source[:: SAMPLE_RATE // 120] = 1.0
    out = source
    for freq, radius in ((700, 0.96), (1200, 0.96), (2600, 0.95), (3400, 0.94)):
        angle = 2 * np.pi * freq / SAMPLE_RATE
        out = lfilter([1.0], [1.0, -2 * radius * np.cos(angle), radius**2], out)
    return (out / np.abs(out).max() * 0.5).astype(np.float32)


def log_spectrum(x: np.ndarray) -> np.ndarray:
    _, power = welch(x, SAMPLE_RATE, nperseg=512)
    return np.log(power + 1e-12)


def settings(tmp_path, **kwargs) -> AudioSettings:
    return AudioSettings(models_dir=tmp_path, **kwargs)


def test_mcadams_changes_spectrum_keeps_length(tmp_path, tts):
    mono = tts(TEXT_1, GOSIA)
    converter = McAdamsConverter(settings(tmp_path), rng=random.Random(1))

    out = converter.convert(mono, "S1")

    assert out.dtype == np.float32
    assert abs(len(out) - len(mono)) <= SAMPLE_RATE // 100
    assert np.isfinite(out).all()
    assert np.corrcoef(log_spectrum(mono), log_spectrum(out))[0, 1] < 0.9


def test_mcadams_moves_formants(tmp_path):
    """Sygnał z formantami (brak sieci i Pipera nie wyklucza testu): F1 przesuwa się w górę."""
    mono = formant_signal()
    converter = McAdamsConverter(settings(tmp_path), rng=random.Random(1))

    out = converter.convert(mono, "S1")

    assert len(out) == len(mono) and np.isfinite(out).all()
    freqs, before = welch(mono, SAMPLE_RATE, nperseg=512)
    _, after = welch(out, SAMPLE_RATE, nperseg=512)
    low = freqs < 2000
    assert freqs[low][np.argmax(after[low])] > freqs[low][np.argmax(before[low])] + 100


def test_mcadams_same_speaker_same_alpha(tmp_path):
    converter = McAdamsConverter(settings(tmp_path), rng=random.Random(1))
    mono = formant_signal(0.5)

    first = converter.alpha("S1")

    assert converter.alpha("S1") == first
    assert np.array_equal(converter.convert(mono, "S1"), converter.convert(mono, "S1"))
    assert 0.75 <= first <= 0.90


def test_mcadams_handles_silence_and_short_input(tmp_path):
    converter = McAdamsConverter(settings(tmp_path), rng=random.Random(1))

    assert len(converter.convert(np.zeros(SAMPLE_RATE, np.float32), "S1")) == SAMPLE_RATE
    assert np.abs(converter.convert(np.zeros(SAMPLE_RATE, np.float32), "S1")).max() == 0
    assert len(converter.convert(np.ones(100, np.float32) * 0.1, "S1")) == 100
    assert len(converter.convert(np.zeros(0, np.float32), "S1")) == 0


def test_parameter_is_random_per_render(tmp_path):
    first = McAdamsConverter(settings(tmp_path), rng=random.Random(1))
    second = McAdamsConverter(settings(tmp_path), rng=random.Random(2))

    assert first.alpha("S1") != second.alpha("S1")
    assert first.alpha("S1") != first.alpha("S2")
    assert isinstance(McAdamsConverter(settings(tmp_path))._rng, secrets.SystemRandom)
