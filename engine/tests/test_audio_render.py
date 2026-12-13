from pathlib import Path

import numpy as np
import pytest

from velum_engine.audio.render import AudioEdit, apply, plan_edit
from velum_engine.audio.settings import AudioSettings
from velum_engine.contract import AudioRedaction, SpeechSegment, Word

RATE = 48_000
SETTINGS = AudioSettings(models_dir=Path("."))


class InvertingConverter:
    """Atrapa zmiany głosu: odwraca fazę, długość bez zmian."""

    def __init__(self) -> None:
        self.calls: list[tuple[int, str]] = []

    def convert(self, mono16k: np.ndarray, speaker: str) -> np.ndarray:
        self.calls.append((len(mono16k), speaker))
        return -mono16k


def _tone(hz: float, seconds: float, channels: int = 2, rate: int = RATE) -> np.ndarray:
    t = np.arange(int(seconds * rate)) / rate
    return np.tile((0.1 * np.sin(2 * np.pi * hz * t)).astype(np.float32), (channels, 1))


def _dominant_hz(x: np.ndarray, rate: int = RATE) -> float:
    spectrum = np.abs(np.fft.rfft(x * np.hanning(len(x))))
    return float(np.fft.rfftfreq(len(x), 1 / rate)[spectrum.argmax()])


def _dbfs(x: np.ndarray) -> float:
    return 20 * np.log10(max(float(np.sqrt(np.mean(x**2))), 1e-12))


def _segment(speaker, reporter, start, end, redacted=()):
    # Segment z odczytanym słowem (bez słów osoba postronna byłaby wycięta w całości).
    words = [Word("x", start, start + 1)] + [Word("x", s, e, redacted=True) for s, e in redacted]
    return SpeechSegment(speaker, reporter, start, end, words)


def _ms(ms: int, rate: int = RATE) -> int:
    return ms * rate // 1000


def test_beep_replaces_word():
    samples = _tone(300, 3)
    edit = AudioEdit(((1000, 1500),), (), AudioRedaction.BIP)

    out = apply(samples, RATE, edit, None, SETTINGS)

    inside = out[0, _ms(1010) : _ms(1490)]
    assert _dominant_hz(inside) == pytest.approx(1000, abs=20)
    # Amplituda szczytowa -12 dBFS, na wszystkich kanałach.
    assert np.abs(inside).max() == pytest.approx(10 ** (-12 / 20), rel=0.02)
    assert np.array_equal(out[0], out[1])
    assert _dominant_hz(out[0, : _ms(900)]) == pytest.approx(300, abs=20)
    assert np.array_equal(out[:, : _ms(1000)], samples[:, : _ms(1000)])
    assert np.array_equal(out[:, _ms(1500) :], samples[:, _ms(1500) :])
    assert out.dtype == np.float32 and out.shape == samples.shape


def test_beep_fades_in_and_out():
    out = apply(
        _tone(300, 3), RATE, AudioEdit(((1000, 1500),), (), AudioRedaction.BIP), None, SETTINGS
    )
    assert abs(out[0, _ms(1000)]) < 1e-3
    assert np.abs(out[0, _ms(1000) : _ms(1001)]).max() < 0.06
    assert np.abs(out[0, _ms(1499) : _ms(1500)]).max() < 0.06


def test_silence_replaces_word():
    edit = AudioEdit(((1000, 1500),), (), AudioRedaction.CISZA)

    out = apply(_tone(300, 3), RATE, edit, None, SETTINGS)

    assert _dbfs(out[:, _ms(1000) : _ms(1500)]) < -60
    assert _dbfs(out[:, : _ms(900)]) > -30


def test_redaction_is_clamped_to_signal_length():
    out = apply(
        _tone(300, 1), RATE, AudioEdit(((900, 5000),), (), AudioRedaction.CISZA), None, SETTINGS
    )
    assert out.shape[1] == RATE


def test_overlap_is_converted():
    segments = [_segment("S1", True, 0, 4000), _segment("S2", False, 3000, 6000)]

    edit = plan_edit(segments, AudioRedaction.BIP, SETTINGS)

    assert edit.converted == (("S2", 3000, 6000),)


def test_bystander_unknown_is_converted_and_reporter_is_not():
    segments = [_segment("S1", True, 0, 1000), _segment("nieznany", False, 1000, 2000)]
    assert plan_edit(segments, AudioRedaction.BIP, SETTINGS).converted == (
        ("nieznany", 1000, 2000),
    )


def test_plan_merges_touching_segments_of_one_speaker():
    segments = [_segment("S2", False, 0, 1000), _segment("S2", False, 1000, 2000)]
    assert plan_edit(segments, AudioRedaction.BIP, SETTINGS).converted == (("S2", 0, 2000),)


def test_plan_uses_redacted_spans_with_padding():
    segments = [_segment("S2", False, 0, 3000, redacted=[(1000, 1500)])]
    edit = plan_edit(segments, AudioRedaction.CISZA, SETTINGS)
    assert edit.redacted == ((960, 1540),)
    assert edit.style == AudioRedaction.CISZA


def test_reporter_only_untouched():
    samples = _tone(300, 6)
    segments = [_segment("S1", True, 0, 4000), _segment("S2", False, 3000, 6000)]
    edit = plan_edit(segments, AudioRedaction.BIP, SETTINGS)
    converter = InvertingConverter()

    out = apply(samples, RATE, edit, converter, SETTINGS)

    assert np.array_equal(out[:, : _ms(3000)], samples[:, : _ms(3000)])
    assert converter.calls and converter.calls[0][1] == "S2"
    # Środek przedziału osoby postronnej to wynik konwersji (odwrócona faza).
    middle = slice(_ms(3100), _ms(5900))
    assert np.corrcoef(out[0, middle], samples[0, middle])[0, 1] < -0.99
    assert np.array_equal(out[0], out[1])


class ZeroConverter:
    def convert(self, mono16k: np.ndarray, speaker: str) -> np.ndarray:
        return np.zeros_like(mono16k)


def test_bystander_span_is_fully_converted_no_original_left():
    samples = _tone(300, 2)
    edit = AudioEdit((), (("S2", 500, 1500),), AudioRedaction.BIP)

    out = apply(samples, RATE, edit, ZeroConverter(), SETTINGS)

    assert np.array_equal(out[:, : _ms(500)], samples[:, : _ms(500)])
    assert np.array_equal(out[:, _ms(1500) :], samples[:, _ms(1500) :])
    # Zerowy konwerter: w całym przedziale osoby postronnej nie zostaje ani próbka oryginału.
    assert not out[:, _ms(500) : _ms(1500)].any()


def test_converted_voice_fades_in_from_silence_without_original():
    samples = _tone(300, 2)
    out = apply(
        samples,
        RATE,
        AudioEdit((), (("S2", 500, 1500),), AudioRedaction.BIP),
        InvertingConverter(),
        SETTINGS,
    )
    assert out[0, _ms(500)] == 0
    middle = slice(_ms(600), _ms(1400))
    assert np.allclose(out[0, middle], -samples[0, middle], atol=0.01)
    # Narastanie to sam zmieniony głos (faza odwrócona), bez domieszki oryginału.
    ramp = slice(_ms(500), _ms(520))
    assert (out[0, ramp] * samples[0, ramp] <= 1e-9).all()


def test_adjacent_bystanders_leave_no_original_at_handover():
    samples = _tone(300, 3)
    edit = AudioEdit((), (("S2", 0, 1000), ("S3", 1000, 2000)), AudioRedaction.BIP)

    out = apply(samples, RATE, edit, ZeroConverter(), SETTINGS)

    assert not out[:, : _ms(2000)].any()
    assert np.array_equal(out[:, _ms(2000) :], samples[:, _ms(2000) :])


def test_overlapping_bystanders_use_later_speaker_voice():
    class Tag:
        def convert(self, mono16k, speaker):
            return np.full_like(mono16k, 0.1 if speaker == "S2" else 0.2)

    edit = AudioEdit((), (("S2", 0, 2000), ("S3", 1000, 1500)), AudioRedaction.BIP)
    out = apply(_tone(300, 3), RATE, edit, Tag(), SETTINGS)
    assert out[0, _ms(300)] == pytest.approx(0.1, abs=1e-3)
    assert out[0, _ms(1250)] == pytest.approx(0.2, abs=1e-3)
    assert out[0, _ms(1800)] == pytest.approx(0.1, abs=1e-3)


def test_very_short_bystander_interval_is_fully_converted():
    samples = _tone(300, 1)
    for length in (5, 15, 39):
        edit = AudioEdit((), (("S2", 500, 500 + length),), AudioRedaction.BIP)
        out = apply(samples, RATE, edit, ZeroConverter(), SETTINGS)
        assert not out[:, _ms(500) : _ms(500 + length)].any(), length


def test_conversion_resamples_for_input_rate():
    seen = []

    class Spy:
        def convert(self, mono16k, speaker):
            seen.append(len(mono16k))
            return mono16k

    rate = 22_050
    apply(
        _tone(300, 2, 1, rate),
        rate,
        AudioEdit((), (("S2", 0, 1000),), AudioRedaction.BIP),
        Spy(),
        SETTINGS,
    )
    assert seen == [pytest.approx(16_000, abs=2)]


def test_converter_missing_raises():
    with pytest.raises(RuntimeError, match="konwerter"):
        apply(
            _tone(300, 1),
            RATE,
            AudioEdit((), (("S2", 0, 500),), AudioRedaction.BIP),
            None,
            SETTINGS,
        )


def test_beep_is_applied_after_conversion():
    edit = AudioEdit(((1000, 1500),), (("S2", 500, 2000),), AudioRedaction.BIP)
    out = apply(_tone(300, 3), RATE, edit, InvertingConverter(), SETTINGS)
    assert _dominant_hz(out[0, _ms(1010) : _ms(1490)]) == pytest.approx(1000, abs=20)


def test_progress_grows_strictly_during_conversion():
    values: list[float] = []
    edit = AudioEdit(
        (), (("S2", 0, 1000), ("S3", 1500, 2000), ("S2", 2500, 4000)), AudioRedaction.BIP
    )

    apply(_tone(300, 5), RATE, edit, InvertingConverter(), SETTINGS, values.append)

    assert len(values) == 3
    assert all(a < b for a, b in zip(values, values[1:], strict=False))
    assert values[0] > 0 and values[-1] == pytest.approx(1.0)


def test_long_interval_is_converted_in_chunks_with_progress():
    rate = 8_000
    lengths: list[int] = []
    values: list[float] = []

    class Spy:
        def convert(self, mono16k, speaker):
            lengths.append(len(mono16k))
            return mono16k

    samples = _tone(300, 70, 1, rate)
    edit = AudioEdit((), (("S2", 0, 70_000),), AudioRedaction.BIP)

    out = apply(samples, rate, edit, Spy(), SETTINGS, values.append)

    assert len(lengths) == 3 and max(lengths) <= 30 * 16_000 + 2
    assert all(a < b for a, b in zip(values, values[1:], strict=False)) and len(values) == 3
    assert out.shape == samples.shape


def test_bystander_without_words_is_converted_and_cut():
    samples = _tone(300, 4)
    segments = [
        SpeechSegment("S1", True, 0, 1000, []),
        SpeechSegment("S2", False, 1000, 3000, []),
    ]
    edit = plan_edit(segments, AudioRedaction.CISZA, SETTINGS)

    out = apply(samples, RATE, edit, InvertingConverter(), SETTINGS)

    assert edit.converted == (("S2", 1000, 3000),)
    assert edit.redacted == ((1000, 3000),)
    assert _dbfs(out[:, _ms(1000) : _ms(3000)]) < -60
    assert np.array_equal(out[:, : _ms(1000)], samples[:, : _ms(1000)])
    assert np.array_equal(out[:, _ms(3000) :], samples[:, _ms(3000) :])


class NanConverter:
    """Atrapa modelu, który zwraca NaN i nieskończoności (np. przepełnienie w vocoderze)."""

    def convert(self, mono16k: np.ndarray, speaker: str) -> np.ndarray:
        out = np.full_like(mono16k, np.nan)
        out[::2] = np.inf
        return out


def test_non_finite_conversion_becomes_silence(caplog):
    samples = _tone(300, 3)
    edit = AudioEdit((), (("S2", 1000, 2000),), AudioRedaction.BIP)

    with caplog.at_level("WARNING"):
        out = apply(samples, RATE, edit, NanConverter(), SETTINGS)

    # Zamiast śmieci (albo oryginału) cisza: głos osoby postronnej nie zostaje słyszalny.
    assert np.isfinite(out).all()
    assert _dbfs(out[:, _ms(1000) : _ms(2000)]) < -60
    assert np.array_equal(out[:, : _ms(1000)], samples[:, : _ms(1000)])
    assert "niesk" in caplog.text.lower() or "nan" in caplog.text.lower()
