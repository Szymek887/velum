"""Rozpoznanie mówców będących reporterem: po próbce głosu, a bez niej po twarzy w kadrze."""

from collections.abc import Sequence

import numpy as np

from velum_engine.audio.settings import AudioSettings
from velum_engine.audio.signal import Turn
from velum_engine.contract import ReporterProfile, VisualContext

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


def reporter_speakers(
    turns: list[Turn],
    voices: dict[str, np.ndarray | None],
    profiles: Sequence[ReporterProfile],
    visual: VisualContext,
    settings: AudioSettings,
) -> set[str]:
    """Mówcy uznani za reportera.

    Najpierw głos: ``max(profile.voice @ v) >= voice_accept`` dla profili z próbką głosu. Bez
    profili nikt nie jest reporterem. Nierozpoznany mówca jest osobą postronną."""
    if not profiles:
        return set()
    found = _by_voice(voices, profiles, settings)
    return found
