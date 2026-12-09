"""Tekst w kadrze (WF-16): modele PaddleOCR (PP-OCRv6) przez ``rapidocr`` z ramkami słów."""

import logging
from dataclasses import dataclass
from functools import lru_cache

import numpy as np

from velum_engine.vision.geometry import Detection
from velum_engine.vision.settings import VisionSettings


@dataclass
class TextLine:
    """Słowa jednej linii w kolejności czytania; ``payload`` słowa to jego tekst."""

    words: list[Detection]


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
