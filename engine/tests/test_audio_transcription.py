import re
from types import SimpleNamespace

import numpy as np
import pytest

from velum_engine.audio.settings import SAMPLE_RATE, AudioSettings
from velum_engine.audio.signal import Turn
from velum_engine.audio.transcription import Transcriber, chunks
from velum_engine.contract import Language


def test_chunks_split_long_turns():
    result = chunks([Turn("S1", 0, 70_000)], 30_000)

    assert len(result) == 3
    assert all(t.speaker == "S1" for t in result)
    assert result[0].start_ms == 0
    assert result[-1].end_ms == 70_000
    for left, right in zip(result, result[1:], strict=False):
        assert left.end_ms == right.start_ms
    for part in result:
        assert abs((part.end_ms - part.start_ms) - 23_333) <= 1


def test_chunks_keep_short_turns():
    turns = [Turn("S1", 0, 1000), Turn("S2", 1000, 30_000)]

    assert chunks(turns, 30_000) == turns


class FakeModel:
    """Atrapa ``WhisperModel``: zwraca zadane słowa i rozkład języków."""

    def __init__(self, words=None, probs=None):
        self.words = words if words is not None else [(0.5, 0.9, " Cześć,", 0.8)]
        self.probs = probs or [("pl", 0.9)]
        self.calls: list[dict] = []

    def detect_language(self, audio, **kwargs):
        return self.probs[0][0], self.probs[0][1], self.probs

    def transcribe(self, audio, **kwargs):
        self.calls.append(kwargs)
        words = [
            SimpleNamespace(start=s, end=e, word=w, probability=p) for s, e, w, p in self.words
        ]
        segments = [SimpleNamespace(words=words)] if words else []
        return iter(segments), SimpleNamespace(language=kwargs.get("language"))


def make(model, tmp_path):
    return Transcriber(AudioSettings(models_dir=tmp_path), model=model)


def test_words_shifted_to_turn_time(tmp_path):
    mono = np.zeros(15 * SAMPLE_RATE, np.float32)

    segments = make(FakeModel(), tmp_path).transcribe(
        mono, [Turn("S1", 10_000, 12_000)], Language.PL, lambda p: None
    )

    assert len(segments) == 1
    seg = segments[0]
    assert (seg.speaker, seg.is_reporter, seg.language) == ("S1", False, Language.PL)
    assert (seg.start_ms, seg.end_ms) == (10_000, 12_000)
    word = seg.words[0]
    assert (word.start_ms, word.end_ms) == (10_500, 10_900)
    assert word.text == "Cześć,"
    assert word.probability == pytest.approx(0.8)


def test_words_clipped_to_chunk(tmp_path):
    mono = np.zeros(15 * SAMPLE_RATE, np.float32)
    model = FakeModel(words=[(1.5, 2.6, " koniec", 0.5)])

    segments = make(model, tmp_path).transcribe(
        mono, [Turn("S1", 10_000, 12_000)], Language.PL, lambda p: None
    )

    word = segments[0].words[0]
    assert (word.start_ms, word.end_ms) == (11_500, 12_000)


def test_whisper_options(tmp_path):
    model = FakeModel()
    mono = np.zeros(2 * SAMPLE_RATE, np.float32)

    make(model, tmp_path).transcribe(mono, [Turn("S1", 0, 2000)], Language.EN, lambda p: None)

    assert model.calls[0] == {
        "language": "en",
        "word_timestamps": True,
        "vad_filter": False,
        "condition_on_previous_text": False,
        "beam_size": 5,
    }


def test_auto_language_limited_to_pl_en(tmp_path):
    model = FakeModel(probs=[("de", 0.6), ("en", 0.3), ("pl", 0.1)])
    mono = np.zeros(2 * SAMPLE_RATE, np.float32)

    segments = make(model, tmp_path).transcribe(
        mono, [Turn("S1", 0, 2000)], Language.AUTO, lambda p: None
    )

    assert segments[0].language == Language.EN
    assert model.calls[0]["language"] == "en"


def test_chunk_without_words_gives_segment_without_words(tmp_path):
    # Mowa, z której Whisper nie odczytał słów, też jest segmentem: bez niego render nie
    # zmieniłby głosu osoby postronnej (WF-21), a ``_bounds`` nie znałby tury reportera.
    mono = np.zeros(2 * SAMPLE_RATE, np.float32)

    segments = make(FakeModel(words=[]), tmp_path).transcribe(
        mono, [Turn("S1", 0, 2000)], Language.PL, lambda p: None
    )

    assert [(s.speaker, s.start_ms, s.end_ms, s.words, s.language) for s in segments] == [
        ("S1", 0, 2000, [], Language.PL)
    ]


def test_progress_per_chunk(tmp_path):
    mono = np.zeros(70 * SAMPLE_RATE, np.float32)
    calls: list[float] = []

    make(FakeModel(), tmp_path).transcribe(mono, [Turn("S1", 0, 70_000)], Language.PL, calls.append)

    assert calls == pytest.approx([1 / 3, 2 / 3, 1.0])


def test_progress_exception_propagates(tmp_path):
    mono = np.zeros(2 * SAMPLE_RATE, np.float32)

    def progress(value: float) -> None:
        raise KeyError

    with pytest.raises(KeyError):
        make(FakeModel(), tmp_path).transcribe(mono, [Turn("S1", 0, 2000)], Language.PL, progress)


@pytest.mark.models
def test_language_per_segment(audio_models_dir, tts):
    pl = tts(
        "Dzień dobry, nazywam się Anna i dzisiaj opowiem państwu o naszym projekcie.",
        "pl_PL-gosia-medium",
    )
    en = tts(
        "Hello, my name is John and today I will talk about our project.", "en_US-lessac-medium"
    )
    gap = np.zeros(SAMPLE_RATE, np.float32)
    mono = np.concatenate([pl, gap, en])
    turns = [
        Turn("S1", 0, len(pl) * 1000 // SAMPLE_RATE),
        Turn("S2", (len(pl) + len(gap)) * 1000 // SAMPLE_RATE, len(mono) * 1000 // SAMPLE_RATE),
    ]

    segments = Transcriber(
        AudioSettings(models_dir=audio_models_dir, whisper_model="tiny")
    ).transcribe(mono, turns, Language.AUTO, lambda p: None)

    assert [s.language for s in segments] == [Language.PL, Language.EN]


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
def test_transcript_matches_text(audio_models_dir, tts):
    text = "Nazywam się Jan Kowalski i mieszkam w Krakowie."
    mono = tts(text, "pl_PL-gosia-medium")
    turns = [Turn("S1", 0, len(mono) * 1000 // SAMPLE_RATE)]

    segments = Transcriber(
        AudioSettings(models_dir=audio_models_dir, whisper_model="tiny")
    ).transcribe(mono, turns, Language.PL, lambda p: None)

    hypothesis = _normalize(" ".join(w.text for s in segments for w in s.words))
    wer = _wer(_normalize(text), hypothesis)
    assert wer <= 0.35, f"WER={wer:.2f}, transkrypcja: {hypothesis}"


def test_missing_whisper_model_explains_how_to_fix(tmp_path):
    settings = AudioSettings(models_dir=tmp_path, whisper_model="large-v3-turbo")

    with pytest.raises(FileNotFoundError) as error:
        Transcriber(settings)

    message = str(error.value)
    assert "large-v3-turbo" in message
    assert str(tmp_path) in message
    assert "VELUM_WHISPER_MODEL" in message
