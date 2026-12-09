import io

import numpy as np
import pytest

from velum_engine import pii
from velum_engine.audio import analyzer as module
from velum_engine.audio.analyzer import SpeechAnalyzer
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
