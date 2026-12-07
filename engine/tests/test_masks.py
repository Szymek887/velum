import numpy as np
import pytest

from velum_engine.contract import Box, MaskStyle
from velum_engine.masks import apply, expand


def _planes(width: int, height: int, value: int, dtype=np.uint8):
    return (
        np.full((height, width), value, dtype),
        np.full((height // 2, width // 2), value, dtype),
        np.full((height // 2, width // 2), value, dtype),
    )


def test_expand_grows_15_percent():
    assert expand(Box(0, 100, 100, 200, 100), 1920, 1080) == (84, 92, 316, 208)


def test_expand_clips_and_aligns_to_even():
    rect = expand(Box(0, 1890, 1060, 31, 19), 1920, 1080)
    assert rect is not None
    x0, y0, x1, y1 = rect
    assert all(v % 2 == 0 for v in rect)
    assert 0 <= x0 < x1 <= 1920 and 0 <= y0 < y1 <= 1080
    assert x0 <= 1890 and y0 <= 1060


def test_expand_outside_frame_returns_none():
    assert expand(Box(0, 2000, 10, 50, 50), 1920, 1080) is None


@pytest.mark.parametrize(("bit_depth", "dtype"), [(8, np.uint8), (10, np.uint16)])
def test_fill_covers_whole_rect_and_nothing_else(bit_depth, dtype):
    y, u, v = _planes(64, 48, 200, dtype)
    apply((y, u, v), (8, 4, 24, 20), MaskStyle.WYPELNIENIE, object_h=14, bit_depth=bit_depth)
    shift = bit_depth - 8
    assert (y[4:20, 8:24] == 16 << shift).all()
    assert (u[2:10, 4:12] == 128 << shift).all() and (v[2:10, 4:12] == 128 << shift).all()
    y[4:20, 8:24] = 200
    u[2:10, 4:12] = 200
    v[2:10, 4:12] = 200
    assert (y == 200).all() and (u == 200).all() and (v == 200).all()


def test_pixelation_block_at_least_one_fifth_of_object_height():
    rng = np.random.default_rng(1)
    y = rng.integers(0, 255, (100, 100), dtype=np.uint8)
    u = rng.integers(0, 255, (50, 50), dtype=np.uint8)
    v = rng.integers(0, 255, (50, 50), dtype=np.uint8)
    apply((y, u, v), (20, 20, 80, 80), MaskStyle.PIKSELIZACJA, object_h=50, bit_depth=8)
    for by in range(20, 80, 10):
        for bx in range(20, 80, 10):
            block = y[by : by + 10, bx : bx + 10]
            assert (block == block[0, 0]).all()
    for by in range(10, 40, 5):
        for bx in range(10, 40, 5):
            block = u[by : by + 5, bx : bx + 5]
            assert (block == block[0, 0]).all()


def test_pixelation_destroys_detail():
    rng = np.random.default_rng(2)
    y = rng.integers(0, 255, (100, 100), dtype=np.uint8)
    u, v = np.zeros((50, 50), np.uint8), np.zeros((50, 50), np.uint8)
    apply((y, u, v), (0, 0, 60, 60), MaskStyle.PIKSELIZACJA, object_h=30, bit_depth=8)
    blocks = (60 // 6) ** 2
    assert len(np.unique(y[:60, :60])) <= blocks
