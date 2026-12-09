import numpy as np
import pytest

from velum_engine.audio.diarization import Diarizer
from velum_engine.audio.settings import SAMPLE_RATE, AudioSettings

pytestmark = pytest.mark.models

TEXT_A = "Dzień dobry, nazywam się Anna i dzisiaj opowiem państwu o naszym projekcie."
TEXT_B = "Witam serdecznie, tu Marek, chciałbym dodać kilka uwag do wcześniejszej wypowiedzi."


def test_diarize_two_voices(audio_models_dir, tts):
    a1 = tts(TEXT_A, "pl_PL-gosia-medium")
    b = tts(TEXT_B, "pl_PL-darkman-medium")
    a2 = tts(TEXT_A, "pl_PL-gosia-medium")
    gap = np.zeros(SAMPLE_RATE, np.float32)
    mono = np.concatenate([a1, gap, b, gap, a2])
    bounds = np.cumsum([0, len(a1) + len(gap), len(b) + len(gap), len(a2)]) * 1000 // SAMPLE_RATE

    turns = Diarizer(AudioSettings(models_dir=audio_models_dir)).diarize(mono, lambda p: None)

    assert {t.speaker for t in turns} == {"S1", "S2"}
    first, last = turns[0], turns[-1]
    assert first.speaker == last.speaker == "S1"
    middle = [t for t in turns if t.speaker == "S2"]
    assert abs(first.start_ms - 0) <= 500
    assert abs(first.end_ms - (bounds[1] - 1000)) <= 500
    assert abs(middle[0].start_ms - bounds[1]) <= 500
    assert abs(middle[-1].end_ms - (bounds[2] - 1000)) <= 500
    assert abs(last.start_ms - bounds[2]) <= 500
    assert abs(last.end_ms - bounds[3]) <= 500


def test_diarize_silence(audio_models_dir):
    mono = np.zeros(10 * SAMPLE_RATE, np.float32)

    turns = Diarizer(AudioSettings(models_dir=audio_models_dir)).diarize(mono, lambda p: None)

    assert turns == []


def test_diarize_reports_progress(audio_models_dir, tts):
    mono = tts(TEXT_A, "pl_PL-gosia-medium")
    calls: list[float] = []

    Diarizer(AudioSettings(models_dir=audio_models_dir)).diarize(mono, calls.append)

    assert len(calls) >= 2
    assert calls[-1] == 1.0
