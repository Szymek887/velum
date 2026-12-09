"""Dekodowanie zdjęć profilu reportera (bez modeli)."""

import io

import pytest
from PIL import Image

from velum_engine.vision.faces import _decode


def _image(fmt: str) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (40, 30), (200, 100, 50)).save(buf, format=fmt)
    return buf.getvalue()


@pytest.mark.parametrize("fmt", ["JPEG", "PNG"])
def test_jpeg_and_png_accepted(fmt):
    assert _decode(_image(fmt)).shape == (30, 40, 3)


@pytest.mark.parametrize("fmt", ["BMP", "TIFF", "GIF", "WEBP"])
def test_other_formats_rejected(fmt):
    # README i komunikat błędu mówią o JPEG i PNG; inne dekodery Pillow to zbędna
    # powierzchnia ataku dla danych z sieci.
    with pytest.raises(ValueError, match="JPEG i PNG"):
        _decode(_image(fmt))
