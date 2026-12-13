import numpy as np
import pytest

from velum_engine.audio.settings import SAMPLE_RATE, AudioSettings
from velum_engine.audio.signal import speech_spans
from velum_engine.audio.voice import VOICE_DIM, VoiceEmbedder

pytestmark = pytest.mark.models

TEXT_1 = "Dzień dobry, nazywam się Anna i dzisiaj opowiem państwu o naszym projekcie badawczym."
TEXT_2 = "Wczoraj wieczorem poszliśmy na długi spacer nad rzeką, a potem wróciliśmy do domu."


@pytest.fixture(scope="module")
def embedder(audio_models_dir):
    return VoiceEmbedder(AudioSettings(models_dir=audio_models_dir))


def vector(embedder, mono):
    result = embedder.embed(mono, speech_spans(mono, SAMPLE_RATE))
    assert result is not None
    return result


def test_same_voice_similar(embedder, tts):
    a = vector(embedder, tts(TEXT_1, "pl_PL-gosia-medium"))
    b = vector(embedder, tts(TEXT_2, "pl_PL-gosia-medium"))

    assert a.shape == (VOICE_DIM,)
    assert float(a @ b) >= 0.60


def test_different_voices_dissimilar(embedder, tts):
    a = vector(embedder, tts(TEXT_1, "pl_PL-gosia-medium"))
    b = vector(embedder, tts(TEXT_1, "pl_PL-darkman-medium"))

    assert float(a @ b) < 0.40


def test_short_speech_returns_none(embedder, tts):
    mono = tts(TEXT_1, "pl_PL-gosia-medium")[:SAMPLE_RATE]

    assert embedder.embed(mono, [(0, 1000)]) is None


def test_embedding_is_normalised(embedder, tts):
    assert np.linalg.norm(vector(embedder, tts(TEXT_1, "pl_PL-gosia-medium"))) == pytest.approx(1.0)


def test_embed_sample_returns_speech_seconds(embedder, tts):
    mono = tts(TEXT_1, "pl_PL-gosia-medium")

    vec, seconds = embedder.embed_sample(mono)

    assert vec.shape == (VOICE_DIM,)
    assert 2.0 < seconds <= len(mono) / SAMPLE_RATE
