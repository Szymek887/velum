import io
import shutil
import subprocess

import numpy as np
import pytest

from velum_engine.contract import Box
from velum_engine.media import probe
from velum_engine.testing import make_media
from velum_engine.vision.geometry import Detection, to_box, to_stored, upright

W, H = 64, 48


def _marked() -> np.ndarray:
    img = np.zeros((H, W, 3), np.uint8)
    img[0:10, 0:20] = 255  # znacznik w lewym górnym rogu zapisu
    return img


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
def test_upright_matches_player_orientation(rotation):
    # Ustalone przez autorotację ffmpeg (jak odtwarzacz): obrót o ``rotation`` przeciwnie
    # do ruchu wskazówek zegara.
    assert np.array_equal(upright(_marked(), rotation), np.rot90(_marked(), rotation // 90))


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="brak ffmpeg w PATH")
@pytest.mark.parametrize("rotation", [90, 270])
def test_upright_matches_ffmpeg_autorotate(tmp_path, rotation):
    pattern = np.zeros((720, 1280, 3), np.uint8)
    pattern[0:200, 0:300] = 255
    src = tmp_path / "in.mp4"
    make_media(src, rotation=rotation, frames=2, audio=None, pattern=lambda i: pattern)
    with src.open("rb") as f:
        info = probe(f)
    raw = subprocess.run(
        ["ffmpeg", "-loglevel", "error", "-i", str(src), "-frames:v", "1"]
        + ["-pix_fmt", "gray", "-f", "rawvideo", "-"],
        capture_output=True,
        check=True,
    ).stdout
    shown = np.frombuffer(raw, np.uint8).reshape(1280, 720) > 128
    assert ((upright(pattern, info.rotation)[..., 0] > 128) == shown).mean() > 0.98


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
def test_to_stored_roundtrip(rotation):
    img = np.arange(H * W * 3, dtype=np.uint32).reshape(H, W, 3)
    up = upright(img, rotation)
    det = Detection(5, 7, 17, 13, 0.9)
    stored = to_stored(det, rotation, W, H)
    crop_up = up[7:13, 5:17]
    crop = img[int(stored.y0) : int(stored.y1), int(stored.x0) : int(stored.x1)]
    assert np.array_equal(np.rot90(crop, rotation // 90), crop_up)
    assert stored.score == 0.9


def test_to_box_clips_to_frame():
    assert to_box(Detection(-5, 40, 10, 60, 1), 3, W, H) == Box(3, 0, 40, 10, 8)
    assert to_box(Detection(70, 0, 90, 10, 1), 3, W, H) is None


def test_to_box_rounds_outward():
    assert to_box(Detection(10.6, 20.4, 30.2, 40.9, 1), 0, 100, 100) == Box(0, 10, 20, 21, 21)


def test_upright_rejects_odd_rotation():
    with pytest.raises(ValueError):
        upright(_marked(), 45)


def test_probe_reports_rotation_for_phone_video():
    buf = io.BytesIO()
    make_media(buf, rotation=90, frames=2, audio=None)
    assert probe(buf).rotation == 90
