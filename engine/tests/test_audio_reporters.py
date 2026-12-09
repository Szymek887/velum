import numpy as np

from velum_engine.audio.reporters import reporter_speakers
from velum_engine.audio.settings import AudioSettings
from velum_engine.audio.signal import Turn
from velum_engine.contract import (
    NO_VISUAL,
    Box,
    ReporterProfile,
    Track,
    TrackCategory,
    VisualContext,
)

SETTINGS = AudioSettings(models_dir=".")  # type: ignore[arg-type]
FACE = np.zeros((1, 512), np.float32)


def unit(index: int, dim: int = 192) -> np.ndarray:
    vector = np.zeros(dim, np.float32)
    vector[index] = 1.0
    return vector


def profile(pid: int, voice: np.ndarray | None) -> ReporterProfile:
    return ReporterProfile(id=pid, face=FACE, voice=voice)


def visible(frames: range, *, reporter: bool = True) -> Track:
    boxes = [Box(frame=f, x=0, y=0, w=10, h=10) for f in frames]
    return Track(TrackCategory.TWARZ, boxes, 0.9, is_reporter=reporter)


def context(*tracks: Track, frames: int = 100) -> VisualContext:
    # Klatka co 100 ms: klatka ``f`` obejmuje [100 f, 100 (f + 1)).
    return VisualContext(tracks=tracks, frame_ms=tuple(range(0, frames * 100, 100)))


# S1 mówi w klatkach 0-39 (0-4 s), S2 w klatkach 50-89 (5-9 s).
TURNS = [Turn("S1", 0, 4000), Turn("S2", 5000, 9000)]


def test_voice_match_marks_reporter():
    voices = {"S1": unit(0), "S2": unit(1)}

    assert reporter_speakers(TURNS, voices, [profile(1, unit(1))], NO_VISUAL, SETTINGS) == {"S2"}


def test_voice_below_threshold_is_bystander():
    near = 0.49 * unit(1) + np.sqrt(1 - 0.49**2) * unit(5)
    voices = {"S1": unit(0), "S2": near.astype(np.float32)}

    assert reporter_speakers(TURNS, voices, [profile(1, unit(1))], NO_VISUAL, SETTINGS) == set()


def test_face_visible_while_speaking():
    visual = context(visible(range(0, 40)))
    voices = {"S1": None, "S2": None}

    assert reporter_speakers(TURNS, voices, [profile(1, None)], visual, SETTINGS) == {"S1"}


def test_two_shot_is_ambiguous():
    visual = context(visible(range(0, 90)))
    voices = {"S1": None, "S2": None}

    assert reporter_speakers(TURNS, voices, [profile(1, None)], visual, SETTINGS) == set()


def test_face_not_reporter_is_ignored():
    visual = context(visible(range(0, 40), reporter=False))
    voices = {"S1": None, "S2": None}

    assert reporter_speakers(TURNS, voices, [profile(1, None)], visual, SETTINGS) == set()


def test_face_below_share_is_not_enough():
    # Twarz widoczna przez 70% mowy S1 (< 80%).
    visual = context(visible(range(0, 28)))

    assert reporter_speakers(TURNS, {}, [profile(1, None)], visual, SETTINGS) == set()


def test_other_speaker_seen_more_than_half_blocks():
    # S1 widoczny cały czas mowy, S2 przez 60% mowy (> 0,5 udziału S1), ale poniżej progu 80%.
    visual = context(visible(range(0, 40)), visible(range(50, 74)))

    assert reporter_speakers(TURNS, {}, [profile(1, None)], visual, SETTINGS) == set()


def test_other_speaker_seen_up_to_half_allowed():
    visual = context(visible(range(0, 40)), visible(range(50, 70)))

    assert reporter_speakers(TURNS, {}, [profile(1, None)], visual, SETTINGS) == {"S1"}


def test_offscreen_reporter_needs_voice():
    visual = context()
    voices = {"S1": unit(0), "S2": unit(1)}

    assert reporter_speakers(TURNS, voices, [profile(1, unit(0))], visual, SETTINGS) == {"S1"}
    assert reporter_speakers(TURNS, voices, [profile(1, None)], visual, SETTINGS) == set()


def test_several_reporters():
    voices = {"S1": unit(0), "S2": unit(1)}
    profiles = [profile(1, unit(0)), profile(2, unit(1))]

    assert reporter_speakers(TURNS, voices, profiles, NO_VISUAL, SETTINGS) == {"S1", "S2"}


def test_no_profiles_no_reporters():
    visual = context(visible(range(0, 40)))

    assert reporter_speakers(TURNS, {"S1": unit(0)}, [], visual, SETTINGS) == set()


def test_speaker_with_several_turns_uses_total_time():
    turns = [Turn("S1", 0, 2000), Turn("S2", 2000, 5000), Turn("S1", 5000, 7000)]
    visual = context(visible(range(0, 20)), visible(range(50, 70)))

    assert reporter_speakers(turns, {}, [profile(1, None)], visual, SETTINGS) == {"S1"}


def test_single_speaker_is_not_reporter_by_face():
    # Jeden mówca w diaryzacji: twarz reportera w kadrze nie dowodzi, że to on mówi (rozmówca
    # spoza kadru, reporter słucha); reguła twarzy nie ma z kim porównać.
    visual = context(visible(range(0, 90)))

    assert (
        reporter_speakers([Turn("S1", 0, 9000)], {"S1": None}, [profile(1, None)], visual, SETTINGS)
        == set()
    )


def test_other_speaker_with_too_little_speech_does_not_count():
    # S2 mówi 1 s (< 3 s): porównanie z nim jest za słabe, więc reguła nie rozstrzyga.
    turns = [Turn("S1", 0, 8000), Turn("S2", 8500, 9500)]
    visual = context(visible(range(0, 80)))

    assert (
        reporter_speakers(turns, {"S1": None, "S2": None}, [profile(1, None)], visual, SETTINGS)
        == set()
    )


def test_other_speaker_below_tenth_of_speech_does_not_count():
    # S2 mówi 3 s, ale to mniej niż 10% całej mowy (40 s).
    turns = [Turn("S1", 0, 37_000), Turn("S2", 37_000, 40_000)]
    visual = context(visible(range(0, 370)), frames=400)

    assert (
        reporter_speakers(turns, {"S1": None, "S2": None}, [profile(1, None)], visual, SETTINGS)
        == set()
    )


def test_single_speaker_still_recognised_by_voice():
    turns = [Turn("S1", 0, 9000)]

    assert reporter_speakers(
        turns, {"S1": unit(1)}, [profile(1, unit(1))], NO_VISUAL, SETTINGS
    ) == {"S1"}
