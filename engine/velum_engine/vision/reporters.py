"""Rozpoznanie reportera (WF-14, NF-06): porównanie ścieżki twarzy z profilami.

Ścieżka jest reprezentowana przez znormalizowaną średnią wektorów ArcFace z jej najlepszych
klatek, a profil przez wektory jego zdjęć; liczy się najbliższe zdjęcie najbliższego
profilu. Dopasowanie poniżej progu akceptacji nigdy nie odsłania twarzy (rozdz. 7.2).
"""

from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

from velum_engine.contract import ReporterProfile


@dataclass(frozen=True)
class Match:
    similarity: float
    is_reporter: bool
    needs_review: bool


def match(
    samples: list[np.ndarray],
    profiles: Sequence[ReporterProfile],
    *,
    accept: float,
    review: float,
) -> Match:
    if not samples or not profiles:
        return Match(0.0, False, False)
    centroid = np.mean(np.stack(samples).astype(np.float32), axis=0)
    norm = float(np.linalg.norm(centroid))
    if norm == 0:
        return Match(0.0, False, False)
    centroid /= norm
    similarity = max(float(np.max(profile.face @ centroid)) for profile in profiles)
    if similarity >= accept:
        return Match(similarity, True, False)
    return Match(similarity, False, similarity >= review)
