"""Maski obrazu (WF-17): jednolite wypełnienie albo pikselizacja grubymi blokami.

Maski działają bezpośrednio na płaszczyznach Y, U, V obrazu 4:2:0, więc nie ma konwersji
kolorów ani utraty głębi bitowej. Prostokąt jest wyrównany do parzystych współrzędnych,
żeby maska obejmowała całe próbki chrominancji.
"""

import math

import numpy as np

from velum_engine.contract import Box, MaskStyle

# Obszar maski jest powiększony o 15% względem wykrytego (WF-17).
MARGIN = 0.15

Rect = tuple[int, int, int, int]
Planes = tuple[np.ndarray, np.ndarray, np.ndarray]


def _down_even(value: float) -> int:
    v = math.floor(value)
    return v - (v % 2)


def _up_even(value: float) -> int:
    v = math.ceil(value)
    return v + (v % 2)


def expand(box: Box, width: int, height: int) -> Rect | None:
    """Ramka powiększona o 15% wokół środka, przycięta do kadru; ``None`` poza kadrem."""
    dx, dy = box.w * MARGIN / 2, box.h * MARGIN / 2
    x0 = max(0, _down_even(box.x - dx))
    y0 = max(0, _down_even(box.y - dy))
    x1 = min(width - width % 2, _up_even(box.x + box.w + dx))
    y1 = min(height - height % 2, _up_even(box.y + box.h + dy))
    if x0 >= x1 or y0 >= y1:
        return None
    return x0, y0, x1, y1


def _pixelate(plane: np.ndarray, x0: int, y0: int, x1: int, y1: int, block: int) -> None:
    for by in range(y0, y1, block):
        for bx in range(x0, x1, block):
            region = plane[by : min(by + block, y1), bx : min(bx + block, x1)]
            region[...] = np.round(region.mean()).astype(plane.dtype)


def apply(planes: Planes, rect: Rect, style: MaskStyle, object_h: int, bit_depth: int) -> None:
    """Nakłada maskę w miejscu na płaszczyznach Y, U, V (U i V w połowie rozdzielczości)."""
    y, u, v = planes
    x0, y0, x1, y1 = rect
    cx0, cy0, cx1, cy1 = x0 // 2, y0 // 2, x1 // 2, y1 // 2
    shift = bit_depth - 8
    if style == MaskStyle.WYPELNIENIE:
        y[y0:y1, x0:x1] = 16 << shift
        u[cy0:cy1, cx0:cx1] = 128 << shift
        v[cy0:cy1, cx0:cx1] = 128 << shift
        return
    # Bok bloku co najmniej 1/5 wysokości obiektu (WF-17), parzysty dla chrominancji.
    block = _up_even(max(object_h, 1) / 5)
    _pixelate(y, x0, y0, x1, y1, block)
    _pixelate(u, cx0, cy0, cx1, cy1, block // 2)
    _pixelate(v, cx0, cy0, cx1, cy1, block // 2)
