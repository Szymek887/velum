"""Tekst w kadrze (WF-16): modele PaddleOCR (PP-OCRv6) przez ``rapidocr`` z ramkami słów."""

import logging
from dataclasses import dataclass
from functools import lru_cache

import numpy as np

from velum_engine.vision.geometry import Detection
from velum_engine.vision.settings import VisionSettings

# Linie należą do jednego bloku tekstu (napis, tabliczka, akapit), gdy odstęp w pionie
# nie przekracza tylu wysokości wyższej z nich, w poziomie choć trochę się pokrywają, a ich
# wysokości różnią się najwyżej tyle razy (czcionka tej samej wielkości). Bez warunku
# wysokości plakat z nazwiskami tuż nad napisem dialogowym (ok. 55 px wobec 85 px przy
# 1080p) sklejał się z nim w jeden blok.
BLOCK_GAP = 1.0
BLOCK_HEIGHT_RATIO = 1.3


@dataclass
class TextLine:
    """Słowa jednej linii w kolejności czytania; ``payload`` słowa to jego tekst."""

    words: list[Detection]

    @property
    def box(self) -> tuple[float, float, float, float]:
        return (
            min(w.x0 for w in self.words),
            min(w.y0 for w in self.words),
            max(w.x1 for w in self.words),
            max(w.y1 for w in self.words),
        )


def _same_block(a: TextLine, b: TextLine) -> bool:
    ax0, ay0, ax1, ay1 = a.box
    bx0, by0, bx1, by1 = b.box
    if min(ax1, bx1) <= max(ax0, bx0):
        return False
    ha, hb = ay1 - ay0, by1 - by0
    if max(ha, hb) > BLOCK_HEIGHT_RATIO * min(ha, hb):
        return False
    gap = max(ay0, by0) - min(ay1, by1)
    return gap <= BLOCK_GAP * max(ay1 - ay0, by1 - by0)


def blocks(lines: list[TextLine]) -> list[list[TextLine]]:
    """Linie zgrupowane w bloki leżących obok siebie, każdy w kolejności czytania.

    Dane osobowe są szukane w każdym bloku osobno: numer albo nazwisko przeniesione do
    następnej linii zostaje razem, a słowa z różnych szyldów w kadrze nie sklejają się
    w jedno „nazwisko”.
    """
    parent = list(range(len(lines)))

    def root(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i in range(len(lines)):
        for j in range(i + 1, len(lines)):
            if _same_block(lines[i], lines[j]):
                parent[root(j)] = root(i)
    grouped: dict[int, list[TextLine]] = {}
    for i, line in enumerate(lines):
        grouped.setdefault(root(i), []).append(line)
    return [sorted(group, key=lambda line: line.box[1]) for group in grouped.values()]


@lru_cache(maxsize=1)
def _ocr():
    from rapidocr import RapidOCR

    engine = RapidOCR()
    # RapidOCR loguje każde wywołanie (INFO) i każdą klatkę bez tekstu (WARNING).
    logging.getLogger("RapidOCR").setLevel(logging.ERROR)
    return engine


def _word(text: str, score: float, points, threshold: float) -> Detection | None:
    # Pusta klatka daje jedno „słowo” bez ramki.
    if points is None or score < threshold or not text.strip():
        return None
    pts = np.asarray(points, dtype=float)
    return Detection(
        float(pts[:, 0].min()),
        float(pts[:, 1].min()),
        float(pts[:, 0].max()),
        float(pts[:, 1].max()),
        float(score),
        text.strip(),
    )


class TextDetector:
    def __init__(self, settings: VisionSettings) -> None:
        self.settings = settings

    def detect(self, bgr: np.ndarray) -> list[TextLine]:
        out = _ocr()(bgr, return_word_box=True)
        lines = []
        for line in out.word_results or ():
            # Pusta klatka daje zamiast linii samo „słowo” ``("", 1.0, None)``.
            if line and isinstance(line[0], str):
                continue
            words = [
                _word(text, score, pts, self.settings.text_threshold) for text, score, pts in line
            ]
            kept = [w for w in words if w is not None]
            if kept:
                lines.append(TextLine(kept))
        return lines
