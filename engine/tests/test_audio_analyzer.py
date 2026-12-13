import io

import numpy as np
import pytest

from velum_engine import pii
from velum_engine.audio import analyzer as module
from velum_engine.audio.analyzer import SpeechAnalyzer
from velum_engine.audio.render import apply, plan_edit
from velum_engine.audio.settings import SAMPLE_RATE, AudioSettings
from velum_engine.audio.signal import Turn
from velum_engine.contract import (
    AudioRedaction,
    Category,
    Container,
    JobConfig,
    Language,
    MaskStyle,
    MediaInfo,
    ReporterProfile,
    SpeechSegment,
    VideoCodec,
    Word,
)

SETTINGS = AudioSettings(models_dir=".")  # type: ignore[arg-type]
SECONDS = 10
MONO = np.full(SECONDS * SAMPLE_RATE, 0.1, np.float32)


class FakeDiarizer:
    def __init__(self, turns):
        self.turns = turns

    def diarize(self, mono, progress):
        progress(0.0)
        progress(1.0)
        return list(self.turns)


class FakeTranscriber:
    def __init__(self, fail=False):
        self.fail = fail
        self.calls: list[list[Turn]] = []

    def transcribe(self, mono, turns, language, progress):
        self.calls.append(list(turns))
        if self.fail:
            raise RuntimeError("Whisper")
        result = []
        for done, turn in enumerate(turns, 1):
            words = [Word("PESEL", turn.start_ms, turn.start_ms + 100)]
            result.append(
                SpeechSegment(
                    turn.speaker, False, turn.start_ms, turn.end_ms, words, language=Language.PL
                )
            )
            progress(done / len(turns))
        return result


class FakeEmbedder:
    def __init__(self, vectors):
        self.vectors = vectors
        self.calls: list[tuple[int, list]] = []

    def embed(self, mono, spans):
        self.calls.append((mono.size, spans))
        return self.vectors.pop(0)


def info() -> MediaInfo:
    return MediaInfo(
        container=Container.MP3,
        video_codec=VideoCodec.BRAK,
        audio_codec=None,
        width=None,
        height=None,
        rotation=0,
        fps=None,
        frame_count=None,
        duration_s=SECONDS,
        bit_depth=None,
    )


def config(*, reporters=()) -> JobConfig:
    return JobConfig(
        categories=frozenset(Category),
        text_strict_mode=False,
        language=Language.PL,
        reporter_ids=(),
        mask_style=MaskStyle.WYPELNIENIE,
        audio_redaction=AudioRedaction.BIP,
        reporters=reporters,
    )


@pytest.fixture
def setup(monkeypatch):
    state = {"mono": MONO, "spans": []}
    monkeypatch.setattr(module, "load_mono", lambda source: state["mono"])
    monkeypatch.setattr(module, "speech_spans", lambda mono, rate: state["spans"])
    return state


def make(turns, *, transcriber=None, embedder=None):
    transcriber = transcriber or FakeTranscriber()
    embedder = embedder or FakeEmbedder([])
    analyzer = SpeechAnalyzer(
        SETTINGS,
        diarizer=lambda: FakeDiarizer(turns),
        transcriber=lambda: transcriber,
        embedder=lambda: embedder,
    )
    return analyzer, transcriber, embedder


def run(analyzer, cfg=None, progress=lambda value: None):
    return analyzer.analyze(io.BytesIO(), info(), cfg or config(), progress)


def test_segments_have_language_and_speaker(setup):
    analyzer, *_ = make([Turn("S1", 0, 3000), Turn("S2", 4000, 7000)])

    segments = run(analyzer)

    assert [(s.speaker, s.language, s.is_reporter) for s in segments] == [
        ("S1", Language.PL, False),
        ("S2", Language.PL, False),
    ]


def test_speech_outside_turns_is_bystander(setup):
    setup["spans"] = [(0, 3000), (5000, 8000)]
    analyzer, transcriber, _ = make([Turn("S1", 0, 3000)])

    segments = run(analyzer)

    assert [(s.speaker, s.is_reporter) for s in segments] == [("S1", False), ("nieznany", False)]
    assert transcriber.calls[0][-1] == Turn("nieznany", 5000, 8000)


def test_no_speech_returns_empty(setup):
    analyzer, transcriber, _ = make([])
    seen: list[float] = []

    assert run(analyzer, progress=seen.append) == []
    assert transcriber.calls == []
    assert seen[-1] == 1.0


def test_empty_signal_returns_empty(setup):
    setup["mono"] = np.zeros(0, np.float32)
    analyzer, transcriber, _ = make([Turn("S1", 0, 3000)])
    seen: list[float] = []

    assert run(analyzer, progress=seen.append) == []
    assert transcriber.calls == []
    assert seen[0] == 0.0 and seen[-1] == 1.0


def test_turns_clamped_to_signal(setup):
    analyzer, transcriber, _ = make(
        [Turn("S1", 8000, 20_000), Turn("S2", 12_000, 15_000), Turn("S3", 5000, 5000)]
    )

    run(analyzer)

    assert transcriber.calls[0] == [Turn("S1", 8000, 10_000)]


def test_progress_called_per_chunk(setup):
    analyzer, *_ = make([Turn("S1", 0, 3000), Turn("S2", 4000, 7000), Turn("S1", 8000, 9000)])
    seen: list[float] = []

    run(analyzer, progress=seen.append)

    assert seen == sorted(seen)
    assert seen[0] == 0.0 and seen[-1] == 1.0
    in_transcription = {round(v, 6) for v in seen if 0.30 < v <= 0.90}
    assert len(in_transcription) >= 3
    assert all(0.0 <= v <= 1.0 for v in seen)


def test_progress_exception_propagates(setup):
    analyzer, *_ = make([Turn("S1", 0, 3000)])

    def progress(value):
        if value > 0.5:
            raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        run(analyzer, progress=progress)
    assert pii._candidates.cache_info().currsize == 0


def test_reporter_voice_skipped_without_profiles(setup):
    analyzer, _, embedder = make([Turn("S1", 0, 3000)])

    run(analyzer)

    assert embedder.calls == []


def test_reporter_marked_by_voice(setup):
    voice = np.zeros(192, np.float32)
    voice[0] = 1.0
    other = np.zeros(192, np.float32)
    other[1] = 1.0
    profile = ReporterProfile(1, np.zeros((1, 512), np.float32), voice=voice)
    setup["spans"] = [(0, 3000), (5000, 8000)]
    embedder = FakeEmbedder([voice, other])
    analyzer, *_ = make([Turn("S1", 0, 3000), Turn("S2", 3500, 4500)], embedder=embedder)

    segments = run(analyzer, config(reporters=(profile,)))

    assert {s.speaker: s.is_reporter for s in segments} == {
        "S1": True,
        "S2": False,
        "nieznany": False,
    }
    assert [spans for _, spans in embedder.calls] == [[(0, 3000)], [(3500, 4500)]]


@pytest.mark.parametrize("fail", [False, True])
def test_state_cleared_after_analyze(setup, fail):
    profile = ReporterProfile(1, np.zeros((1, 512), np.float32), voice=np.ones(192, np.float32))
    cfg = config(reporters=(profile,))
    transcriber = FakeTranscriber(fail=fail)
    analyzer, *_ = make(
        [Turn("S1", 0, 3000)], transcriber=transcriber, embedder=FakeEmbedder([None])
    )
    pii.find_pii(["PESEL", "44051401359"], Language.PL)

    if fail:
        with pytest.raises(RuntimeError):
            run(analyzer, cfg)
    else:
        run(analyzer, cfg)

    held = list(vars(analyzer).values()) + list(analyzer._models.values())
    assert not any(isinstance(v, (np.ndarray, JobConfig, ReporterProfile)) for v in held)
    assert not any(v is cfg or v is MONO for v in held)
    assert pii._candidates.cache_info().currsize == 0


class ScriptedTranscriber:
    """Atrapa Whispera z zadanymi słowami dla mówcy: lista słów (także pusta) albo ``None``,
    gdy dla tury nie powstaje żaden segment."""

    def __init__(self, script):
        self.script = script

    def transcribe(self, mono, turns, language, progress):
        result = []
        for turn in turns:
            words = self.script(turn)
            if words is not None:
                result.append(
                    SpeechSegment(
                        turn.speaker, False, turn.start_ms, turn.end_ms, words, Language.PL
                    )
                )
        progress(1.0)
        return result


def _tone_48k(seconds: int) -> np.ndarray:
    t = np.arange(seconds * 48_000) / 48_000
    return np.tile((0.1 * np.sin(2 * np.pi * 300 * t)).astype(np.float32), (2, 1))


class _Inverting:
    def convert(self, mono16k, speaker):
        return -mono16k


def _rendered(segments):
    samples = _tone_48k(SECONDS)
    edit = plan_edit(segments, AudioRedaction.BIP, SETTINGS)
    return samples, edit, apply(samples, 48_000, edit, _Inverting(), SETTINGS)


def _span(x, start_ms, end_ms):
    return x[0, start_ms * 48 : end_ms * 48]


@pytest.mark.parametrize("words", [[], None], ids=["bez-slow", "bez-segmentu"])
def test_bystander_without_words_is_converted(setup, words):
    analyzer, *_ = make(
        [Turn("S1", 0, 3000), Turn("S2", 4000, 7000)],
        transcriber=ScriptedTranscriber(
            lambda turn: words if turn.speaker == "S2" else [Word("dzień", 100, 400)]
        ),
    )

    segments = run(analyzer)
    samples, edit, out = _rendered(segments)

    assert ("S2", 4000, 7000) in edit.converted
    assert (4000, 7000) in edit.redacted
    middle = (_span(out, 4100, 6900), _span(samples, 4100, 6900))
    assert np.corrcoef(*middle)[0, 1] < 0.5


@pytest.mark.parametrize("words", [[], None], ids=["bez-slow", "bez-segmentu"])
def test_reporter_without_words_stays_untouched(setup, words):
    voice = np.zeros(192, np.float32)
    voice[0] = 1.0
    profile = ReporterProfile(1, np.zeros((1, 512), np.float32), voice=voice)
    unsure = Word("Kowalski", 3000, 3300, probability=0.1)
    analyzer, *_ = make(
        [Turn("S1", 0, 3000), Turn("S2", 3000, 6000)],
        transcriber=ScriptedTranscriber(lambda turn: words if turn.speaker == "S1" else [unsure]),
        embedder=FakeEmbedder([voice, np.ones(192, np.float32) / np.sqrt(192)]),
    )

    segments = run(analyzer, config(reporters=(profile,)))
    samples, edit, out = _rendered(segments)

    assert {s.speaker: s.is_reporter for s in segments} == {"S1": True, "S2": False}
    # Dopełnienie wycięcia osoby postronnej nie wchodzi w turę reportera bez słów.
    assert edit.redacted and edit.redacted[0][0] >= 3000
    assert np.array_equal(out[:, : 3000 * 48], samples[:, : 3000 * 48])


def test_short_speech_outside_turns_is_converted(setup):
    setup["spans"] = [(0, 3000), (5000, 5600)]
    analyzer, *_ = make([Turn("S1", 0, 3000)], transcriber=ScriptedTranscriber(lambda turn: []))

    segments = run(analyzer)
    samples, edit, out = _rendered(segments)

    assert ("nieznany", 5000, 5600) in edit.converted
    assert np.corrcoef(_span(out, 5050, 5550), _span(samples, 5050, 5550))[0, 1] < 0.5
