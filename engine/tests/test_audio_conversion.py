import random
import re
import secrets
import socket
import time

import numpy as np
import pytest
from scipy.signal import lfilter, welch

from velum_engine.audio.conversion import KnnVcConverter, McAdamsConverter, make_converter
from velum_engine.audio.settings import SAMPLE_RATE, AudioSettings
from velum_engine.audio.signal import Turn, speech_spans
from velum_engine.contract import Language

TEXT_1 = "Dzień dobry, nazywam się Anna i dzisiaj opowiem państwu o naszym projekcie badawczym."
TEXT_2 = "Wczoraj wieczorem poszliśmy na długi spacer nad rzeką, a potem wróciliśmy do domu."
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


class FakeKnnVc:
    """Atrapa modelu kNN-VC: zapisuje zbiór dopasowania, zwraca falę o długości wejścia."""

    sr = SAMPLE_RATE

    def __init__(self):
        self.matching_sets = []
        self.topk = []

    def get_features(self, wav):
        import torch

        return torch.zeros(max(1, wav.shape[-1] // 320), 4)

    def match(self, query, matching_set, topk=4, **kwargs):
        import torch

        self.matching_sets.append(matching_set)
        self.topk.append(topk)
        return torch.full((query.shape[0] * 320,), 0.1)


def fake_targets(tmp_path, count: int = 3):
    import torch

    from velum_engine.models import knnvc_targets

    directory = tmp_path / "knnvc" / "targets"
    directory.mkdir(parents=True)
    for i in range(count):
        torch.save(torch.full((5, 4), float(i)), directory / f"t{i}.pt")
    return knnvc_targets(tmp_path)


def marker(matching_set) -> int:
    return int(matching_set[0, 0].item())


def test_speakers_get_different_targets(tmp_path):
    fake_targets(tmp_path)
    model = FakeKnnVc()
    converter = KnnVcConverter(settings(tmp_path), model=model, rng=random.Random(3))
    mono = formant_signal(1.0)

    out = converter.convert(mono, "S1")
    converter.convert(mono, "S2")
    converter.convert(mono, "S3")
    converter.convert(mono, "S1")

    assert abs(len(out) - len(mono)) <= SAMPLE_RATE // 100
    s1, s2, s3, s1_again = (marker(m) for m in model.matching_sets)
    assert len({s1, s2, s3}) == 3  # pula 3 głosów: każdy mówca inny
    assert s1_again == s1  # ten sam mówca, ten sam głos w całym nagraniu
    assert set(model.topk) == {4}


def test_knnvc_reuses_pool_when_speakers_exceed_targets(tmp_path):
    fake_targets(tmp_path, count=2)
    model = FakeKnnVc()
    converter = KnnVcConverter(settings(tmp_path), model=model)
    mono = formant_signal(0.5)

    for speaker in ("S1", "S2", "S3"):
        converter.convert(mono, speaker)

    assert len(model.matching_sets) == 3


def test_knnvc_scales_to_input_level_and_length(tmp_path):
    fake_targets(tmp_path)
    converter = KnnVcConverter(settings(tmp_path), model=FakeKnnVc())
    mono = formant_signal(1.0)

    out = converter.convert(mono, "S1")

    assert out.dtype == np.float32 and np.isfinite(out).all()
    rms = lambda x: float(np.sqrt(np.mean(x**2)))  # noqa: E731
    assert rms(out) == pytest.approx(rms(mono), rel=0.05)
    assert len(converter.convert(np.zeros(0, np.float32), "S1")) == 0
    assert len(converter.convert(np.zeros(100, np.float32), "S1")) == 100


def test_make_converter_by_method(tmp_path):
    assert isinstance(make_converter(settings(tmp_path, voice_method="mcadams")), McAdamsConverter)
    assert isinstance(make_converter(settings(tmp_path, voice_method="knnvc")), KnnVcConverter)
    with pytest.raises(ValueError):
        make_converter(settings(tmp_path, voice_method="inne"))


@pytest.fixture(scope="module")
def smoke_settings(audio_models_dir):
    return AudioSettings(models_dir=audio_models_dir, whisper_model="tiny")


@pytest.fixture(scope="module")
def smoke_converter(smoke_settings):
    return KnnVcConverter(smoke_settings)


def _vector(embedder, mono):
    result = embedder.embed(mono, speech_spans(mono, SAMPLE_RATE))
    assert result is not None
    return result


@pytest.mark.models
def test_knnvc_hides_speaker(smoke_settings, tts):
    from velum_engine.audio.voice import VoiceEmbedder

    converter = KnnVcConverter(smoke_settings)
    embedder = VoiceEmbedder(smoke_settings)
    one = tts(TEXT_1, GOSIA)
    two = tts(TEXT_2, GOSIA)

    converted_one = converter.convert(one, "S1")
    converted_two = converter.convert(two, "S2")  # inny mówca, więc inny głos docelowy

    accept = smoke_settings.voice_accept
    original = float(_vector(embedder, one) @ _vector(embedder, converted_one))
    between = float(_vector(embedder, converted_one) @ _vector(embedder, converted_two))
    print(f"ECAPA: oryginał-konwersja {original:.3f}, konwersje S1-S2 {between:.3f}")
    assert original < accept
    assert between < accept


def _normalize(text: str) -> list[str]:
    return re.sub(r"[^\w\s]", "", text.lower()).split()


def _wer(reference: list[str], hypothesis: list[str]) -> float:
    d = list(range(len(hypothesis) + 1))
    for i, r in enumerate(reference, 1):
        prev, d[0] = d[0], i
        for j, h in enumerate(hypothesis, 1):
            prev, d[j] = d[j], min(d[j] + 1, d[j - 1] + 1, prev + (r != h))
    return d[-1] / len(reference)


@pytest.mark.models
def test_knnvc_keeps_intelligibility(smoke_settings, tts):
    """WER rośnie o nie więcej niż 0,25 dla każdego głosu docelowego z puli.

    Synteza bez szumu, a każdy z ośmiu głosów oceniany na dwóch zdaniach (WER łączny, 26 słów),
    więc wynik nie zależy od losowania głosu ani od jednego źle rozpoznanego słowa.
    """
    from velum_engine.audio.transcription import Transcriber
    from velum_engine.models import knnvc_targets

    transcriber = Transcriber(smoke_settings)

    def wer(clips: list[np.ndarray], texts: list[str]) -> float:
        errors = words = 0.0
        for mono, text in zip(clips, texts, strict=True):
            turns = [Turn("S1", 0, len(mono) * 1000 // SAMPLE_RATE)]
            segments = transcriber.transcribe(mono, turns, Language.PL, lambda p: None)
            reference = _normalize(text)
            hypothesis = _normalize(" ".join(w.text for s in segments for w in s.words))
            errors += _wer(reference, hypothesis) * len(reference)
            words += len(reference)
        return errors / words

    texts = [TEXT_1, TEXT_2]
    clips = [tts(text, GOSIA, deterministic=True) for text in texts]
    original = wer(clips, texts)
    # Nowy mówca dostaje wolny głos z puli, więc tylu mówców, ile głosów, pokrywa całą pulę.
    converter = KnnVcConverter(smoke_settings, rng=random.Random(0))
    pool = knnvc_targets(smoke_settings.models_dir)
    results = {}
    for i in range(len(pool)):
        converted = [converter.convert(mono, f"S{i}") for mono in clips]
        results[converter._assigned[f"S{i}"].stem] = wer(converted, texts)
    table = ", ".join(f"{name} {value:.2f}" for name, value in sorted(results.items()))
    print(f"WER Whisper tiny: oryginał {original:.2f}, konwersje: {table}")
    assert len(results) == len(pool)
    assert all(value <= original + 0.25 for value in results.values()), results


@pytest.mark.models
def test_knnvc_offline(smoke_settings, tts, monkeypatch):
    def blocked(*args, **kwargs):
        raise OSError("sieć zablokowana w teście")

    monkeypatch.setenv("HF_HUB_OFFLINE", "1")
    monkeypatch.setattr(socket.socket, "connect", blocked)
    mono = tts(TEXT_1, GOSIA)[: 3 * SAMPLE_RATE]

    out = KnnVcConverter(smoke_settings).convert(mono, "S1")

    assert abs(len(out) - len(mono)) <= SAMPLE_RATE // 100


@pytest.mark.models
def test_knnvc_cpu_time_per_second(smoke_converter, tts):
    mono = tts(TEXT_1, GOSIA)
    smoke_converter.convert(mono[:SAMPLE_RATE], "S1")  # rozgrzewka (wczytanie modelu)
    start = time.perf_counter()
    smoke_converter.convert(mono, "S1")
    elapsed = time.perf_counter() - start
    print(f"kNN-VC: {elapsed / (len(mono) / SAMPLE_RATE):.2f} s CPU na 1 s dźwięku")
