"""Obrazy testowe dla detektorów (BGR, uint8). Nie zależą od czcionek systemowych."""

from pathlib import Path

import matplotlib
import numpy as np
from PIL import Image, ImageDraw, ImageFont

FONT = Path(matplotlib.get_data_path()) / "fonts" / "ttf" / "DejaVuSans.ttf"
FONT_BOLD = Path(matplotlib.get_data_path()) / "fonts" / "ttf" / "DejaVuSans-Bold.ttf"

# Tablica w ``plate_scene``: (x0, y0, x1, y1).
PLATE_BOX = (760, 640, 1140, 724)


def _bgr(image: Image.Image) -> np.ndarray:
    return np.ascontiguousarray(np.array(image.convert("RGB"))[:, :, ::-1])


def group_photo() -> np.ndarray:
    """Zdjęcie 6 osób dołączone do pakietu InsightFace."""
    from insightface.data import get_image

    return get_image("t1")


def plate_scene() -> np.ndarray:
    """Syntetyczna polska tablica „KR 1234A” na samochodzie, 1920×1080."""
    image = Image.new("RGB", (1920, 1080), (90, 90, 95))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((500, 350, 1400, 800), 40, fill=(160, 20, 20))
    x0, y0, x1, y1 = PLATE_BOX
    draw.rectangle(PLATE_BOX, fill="white", outline="black", width=3)
    draw.rectangle((x0, y0, x0 + 40, y1), fill=(0, 51, 153))
    font = ImageFont.truetype(str(FONT_BOLD), 60)
    draw.text((x0 + 55, y0 + 8), "KR 1234A", font=font, fill="black")
    return _bgr(image)


def text_scene(lines: list[str], size: tuple[int, int] = (1920, 1080)) -> np.ndarray:
    """Czarny tekst na białym tle, linia pod linią, z polskimi znakami."""
    image = Image.new("RGB", size, "white")
    draw = ImageDraw.Draw(image)
    font = ImageFont.truetype(str(FONT), 60)
    for i, line in enumerate(lines):
        draw.text((100, 200 + 120 * i), line, font=font, fill="black")
    return _bgr(image)
