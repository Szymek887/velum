"""Rozpoznanie mówców będących reporterem: po próbce głosu, a bez niej po twarzy w kadrze."""

from collections.abc import Sequence
from statistics import median

import numpy as np

from velum_engine.audio.settings import AudioSettings
from velum_engine.audio.signal import Turn
from velum_engine.contract import ReporterProfile, TrackCategory, VisualContext

Interval = tuple[int, int]


def _merge(intervals: list[Interval]) -> list[Interval]:
    merged: list[Interval] = []
    for start, end in sorted(intervals):
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


def _visible_intervals(visual: VisualContext) -> list[Interval]:
    """Czas (ms), w którym widoczna jest twarz reportera (dowolna ścieżka ``is_reporter``).

    Ramka ``f`` obejmuje ``[frame_ms[f], frame_ms[f + 1])``; ostatnia trwa tyle, ile mediana
    czasu trwania klatek."""
    times = visual.frame_ms
    if not times:
        return []
    steps = [b - a for a, b in zip(times, times[1:], strict=False) if b > a]
    last = int(median(steps)) if steps else 0
    spans: list[Interval] = []
    for track in visual.tracks:
        if track.category != TrackCategory.TWARZ or not track.is_reporter:
            continue
        for box in track.boxes:
            if not 0 <= box.frame < len(times):
                continue
            end = times[box.frame + 1] if box.frame + 1 < len(times) else times[box.frame] + last
            spans.append((times[box.frame], end))
    return _merge(spans)


def _overlap(first: list[Interval], second: list[Interval]) -> int:
    total = 0
    for a_start, a_end in first:
        for b_start, b_end in second:
            total += max(0, min(a_end, b_end) - max(a_start, b_start))
    return total


def face_shares(turns: list[Turn], visual: VisualContext) -> dict[str, float]:
    """Udział czasu mowy każdego mówcy, w którym widoczna jest twarz reportera."""
    visible = _visible_intervals(visual)
    by_speaker: dict[str, list[Interval]] = {}
    for turn in turns:
        if turn.end_ms > turn.start_ms:
            by_speaker.setdefault(turn.speaker, []).append((turn.start_ms, turn.end_ms))
    shares: dict[str, float] = {}
    for speaker, spans in by_speaker.items():
        merged = _merge(spans)
        total = sum(end - start for start, end in merged)
        shares[speaker] = _overlap(merged, visible) / total
    return shares


def _by_voice(
    voices: dict[str, np.ndarray | None],
    profiles: Sequence[ReporterProfile],
    settings: AudioSettings,
) -> set[str]:
    references = [p.voice for p in profiles if p.voice is not None]
    found: set[str] = set()
    for speaker, vector in voices.items():
        if vector is None:
            continue
        if any(float(reference @ vector) >= settings.voice_accept for reference in references):
            found.add(speaker)
    return found


def _by_face(
    turns: list[Turn], voice_matched: set[str], visual: VisualContext, settings: AudioSettings
) -> set[str]:
    """Reguła twarzy dla mówców bez rozpoznania po głosie.

    Ścieżki twarzy ``is_reporter`` nie niosą informacji, który profil dopasowano, więc reguła
    liczy je łącznie (widoczna jest „twarz reportera”). Kandydat spełnia pierwszy warunek, gdy
    jego udział widoczności ``>= face_share``. Zostaje reporterem, gdy żaden inny mówca (także
    rozpoznany po głosie) nie spełnia pierwszego warunku i wszyscy inni mają udział co najwyżej
    ``0,5`` udziału kandydata. Gdy pierwszy warunek spełnia kilku mówców (np. ujęcie z dwiema
    osobami), reguła nie rozstrzyga: nikt nie jest reporterem (zasada ostrożności)."""
    shares = face_shares(turns, visual)
    passing = [s for s, share in shares.items() if share >= settings.face_share]
    if len(passing) != 1 or passing[0] in voice_matched:
        return set()
    candidate = passing[0]
    limit = 0.5 * shares[candidate]
    if any(share > limit for s, share in shares.items() if s != candidate):
        return set()
    return {candidate}


def reporter_speakers(
    turns: list[Turn],
    voices: dict[str, np.ndarray | None],
    profiles: Sequence[ReporterProfile],
    visual: VisualContext,
    settings: AudioSettings,
) -> set[str]:
    """Mówcy uznani za reportera.

    Najpierw głos: ``max(profile.voice @ v) >= voice_accept`` dla profili z próbką głosu. Gdy
    profil nie ma próbki albo wynik jest poniżej progu, rozstrzyga twarz (``_by_face``). Bez
    profili nikt nie jest reporterem. Nierozpoznany mówca jest osobą postronną."""
    if not profiles:
        return set()
    found = _by_voice(voices, profiles, settings)
    return found | _by_face(turns, found, visual, settings)
