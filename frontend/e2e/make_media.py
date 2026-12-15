"""Krótki materiał z twarzami do testów e2e: zdjęcie grupowe InsightFace (6 osób) przesuwane
w kadrze, z dźwiękiem. Uruchomienie z katalogu głównego repozytorium:

    uv run python frontend/e2e/make_media.py frontend/e2e/.media/wywiad.mp4
"""

import sys
from fractions import Fraction
from pathlib import Path

import cv2
import numpy as np
from insightface.data import get_image

from velum_engine.testing import make_media

W, H, FPS, SECONDS, SHIFT = 1280, 720, 25, 4, 2


def main(out: Path) -> None:
    photo = get_image("t1")
    scale = (H - 120) / photo.shape[0]
    size = (round(photo.shape[1] * scale), H - 120)
    photo = cv2.resize(photo, size, interpolation=cv2.INTER_AREA)
    photo = cv2.cvtColor(photo, cv2.COLOR_BGR2RGB)

    def frame(i: int) -> np.ndarray:
        canvas = np.full((H, W, 3), 110, np.uint8)
        x = 20 + SHIFT * i
        canvas[60 : 60 + photo.shape[0], x : x + photo.shape[1]] = photo[:, : W - x]
        return canvas

    out.parent.mkdir(parents=True, exist_ok=True)
    make_media(out, width=W, height=H, fps=Fraction(FPS), frames=FPS * SECONDS, pattern=frame)


if __name__ == "__main__":
    main(Path(sys.argv[1]))
