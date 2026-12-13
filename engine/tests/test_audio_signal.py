import io
from fractions import Fraction

import av
import numpy as np
import pytest

from velum_engine.audio.signal import AudioTooLong, Turn, load_mono, speech_spans, uncovered
from velum_engine.testing import make_media

RATE = 16_000


def _dominant_hz(mono: np.ndarray) -> float:
    spectrum = np.abs(np.fft.rfft(mono))
    return float(np.argmax(spectrum) * RATE / len(mono))


def test_load_mono_resamples_and_mixes():
    buffer = io.BytesIO()
    make_media(buffer, video=None, frames=50, fps=Fraction(25), tone_hz=440)
    buffer.seek(0)

    mono = load_mono(buffer)

    assert mono.dtype == np.float32
    assert mono.ndim == 1
    assert abs(len(mono) - 2 * RATE) <= 2048
    assert np.abs(mono).max() <= 1.0
    assert abs(_dominant_hz(mono) - 440) <= 5


def test_load_mono_mp3():
    buffer = io.BytesIO()
    with av.open(buffer, "w", format="mp3") as out:
        stream = out.add_stream("mp3", rate=22_050)
        stream.layout = "mono"
        t = np.arange(2 * 22_050) / 22_050
        tone = (0.1 * np.sin(2 * np.pi * 440 * t)).astype(np.float32)
        for start in range(0, len(tone), 1152):
            frame = av.AudioFrame.from_ndarray(
                tone[start : start + 1152][None, :], format="flt", layout="mono"
            )
            frame.sample_rate, frame.pts = 22_050, start
            out.mux(stream.encode(frame))
        out.mux(stream.encode())
    buffer.seek(0)

    mono = load_mono(buffer)

    assert mono.dtype == np.float32
    assert abs(len(mono) - 2 * RATE) <= 2048
    assert abs(_dominant_hz(mono) - 440) <= 5


def test_uncovered_ignores_short_gaps():
    spans = [(0, 5000), (6000, 9000)]
    turns = [(0, 5000)]

    assert uncovered(spans, _turns(turns)) == [(6000, 9000)]
    assert uncovered(spans, _turns(turns), min_ms=4000) == []


def test_uncovered_keeps_short_speech_but_not_vad_padding():
    # Krótkie „tak” osoby postronnej (0,5 s) poza turami też jest mową do zmiany głosu;
    # pomijane są tylko zakładki VAD (``speech_pad_ms`` po obu stronach) przy krawędzi tury.
    spans = [(0, 5150), (6000, 6500), (7000, 7150)]
    turns = [(0, 5000)]

    assert uncovered(spans, _turns(turns)) == [(6000, 6500)]


def _turns(pairs):
    return [Turn("S1", start, end) for start, end in pairs]


def test_speech_spans_finds_speech(tts):
    speech = tts("Dzień dobry, to jest krótka wypowiedź testowa.", "pl_PL-gosia-medium")
    silence = np.zeros(2 * RATE, np.float32)

    spans = speech_spans(np.concatenate([silence, speech, silence]), RATE)

    assert len(spans) == 1
    start, end = spans[0]
    assert abs(start - 2000) <= 400
    assert abs(end - (2000 + len(speech) * 1000 // RATE)) <= 600


def test_load_mono_stops_over_max_seconds():
    buffer = io.BytesIO()
    make_media(buffer, video=None, frames=75, fps=Fraction(25))  # 3 s
    buffer.seek(0)

    with pytest.raises(AudioTooLong):
        load_mono(buffer, max_seconds=1)
    buffer.seek(0)
    assert abs(len(load_mono(buffer, max_seconds=10)) - 3 * RATE) <= 2048
