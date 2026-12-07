"""Orientacja klatki i ramki wykrytych obiektów.

Dekoder zwraca klatki w orientacji zapisu, a ``MediaInfo.rotation`` mówi, jak obrócić je do
wyświetlenia. Detektory twarzy i tekstu wymagają obrazu w pionie, a render maskuje klatki
w orientacji zapisu, więc ramki z detektora przeliczamy z powrotem.
"""

import math
from dataclasses import dataclass
from typing import Any

import numpy as np

from velum_engine.contract import Box


@dataclass(frozen=True)
class Detection:
    """Ramka ``[x0, x1) × [y0, y1)`` w układzie klatki, którą dostał detektor."""

    x0: float
    y0: float
    x1: float
    y1: float
    score: float
    payload: Any = None


def _turns(rotation: int) -> int:
    if rotation % 90:
        raise ValueError(f"Nieobsługiwany obrót: {rotation}")
    return (rotation // 90) % 4


def upright(rgb: np.ndarray, rotation: int) -> np.ndarray:
    """Klatka tak, jak ją pokazuje odtwarzacz.

    ``rotation`` (z ``probe``) to obrót przeciwny do ruchu wskazówek zegara: sprawdzone
    autorotacją ffmpeg, np. iPhone w pionie (``rotation = 90``) daje ``np.rot90(klatka, 1)``.
    """
    turns = _turns(rotation)
    return np.ascontiguousarray(np.rot90(rgb, turns)) if turns else rgb


def to_stored(det: Detection, rotation: int, width: int, height: int) -> Detection:
    """Ramka z obrazu ``upright`` w układzie zapisu o wymiarach ``width × height``."""
    turns = _turns(rotation)
    u0, v0, u1, v1 = det.x0, det.y0, det.x1, det.y1
    if turns == 0:
        x0, y0, x1, y1 = u0, v0, u1, v1
    elif turns == 1:  # (u, v) w pionie → (x = w − v, y = u)
        x0, y0, x1, y1 = width - v1, u0, width - v0, u1
    elif turns == 2:  # → (x = w − u, y = h − v)
        x0, y0, x1, y1 = width - u1, height - v1, width - u0, height - v0
    else:  # → (x = v, y = h − u)
        x0, y0, x1, y1 = v0, height - u1, v1, height - u0
    return Detection(x0, y0, x1, y1, det.score, det.payload)


def to_box(det: Detection, frame: int, width: int, height: int) -> Box | None:
    """Ramka zaokrąglona na zewnątrz i przycięta do kadru; ``None``, gdy nic nie zostaje."""
    x0 = max(0, math.floor(det.x0))
    y0 = max(0, math.floor(det.y0))
    x1 = min(width, math.ceil(det.x1))
    y1 = min(height, math.ceil(det.y1))
    if x1 <= x0 or y1 <= y0:
        return None
    return Box(frame, x0, y0, x1 - x0, y1 - y0)
