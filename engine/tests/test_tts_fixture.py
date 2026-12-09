import numpy as np


def test_tts_returns_16khz_mono(tts):
    audio = tts("Dzień dobry, to jest test.", "pl_PL-gosia-medium")

    assert audio.ndim == 1
    assert audio.dtype == np.float32
    assert 1.0 < len(audio) / 16_000 < 10.0
    assert np.abs(audio).max() > 0.05
