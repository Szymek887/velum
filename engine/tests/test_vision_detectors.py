import io

import cv2
import numpy as np
import pytest

from tests.assets import PLATE_BOX, group_photo, plate_scene, text_scene
from velum_engine.vision.faces import FaceDetector, embed_photo
from velum_engine.vision.geometry import Detection
from velum_engine.vision.plates import PlateDetector
from velum_engine.vision.settings import VisionSettings
from velum_engine.vision.text import TextDetector

pytestmark = pytest.mark.models


@pytest.fixture(scope="module")
def settings(models_dir) -> VisionSettings:
    return VisionSettings(models_dir=models_dir)


def _iou(d: Detection, box) -> float:
    x0, y0, x1, y1 = box
    w = min(d.x1, x1) - max(d.x0, x0)
    h = min(d.y1, y1) - max(d.y0, y0)
    if w <= 0 or h <= 0:
        return 0.0
    inter = w * h
    return inter / ((d.x1 - d.x0) * (d.y1 - d.y0) + (x1 - x0) * (y1 - y0) - inter)


def _jpeg(bgr: np.ndarray) -> bytes:
    ok, data = cv2.imencode(".jpg", bgr)
    assert ok
    return data.tobytes()


def test_faces_found_on_group_photo(settings):
    faces = FaceDetector(settings, embeddings=True).detect(group_photo())
    assert len(faces) == 6
    assert all(f.score >= 0.5 for f in faces)
    assert all(f.payload.shape == (512,) for f in faces)


def test_small_face_found_in_1080p(settings):
    # WF-12: twarz od 24 px wysokości w materiale 1080p.
    photo = group_photo()
    (face, *_) = sorted(FaceDetector(settings, embeddings=False).detect(photo), key=lambda d: d.x0)
    crop = photo[int(face.y0) : int(face.y1), int(face.x0) : int(face.x1)]
    scale = 24 / crop.shape[0]
    small = cv2.resize(crop, (round(crop.shape[1] * scale), 24), interpolation=cv2.INTER_AREA)
    frame = np.full((1080, 1920, 3), 128, np.uint8)
    y, x = 500, 900
    frame[y : y + small.shape[0], x : x + small.shape[1]] = small
    target = (x, y, x + small.shape[1], y + small.shape[0])

    found = FaceDetector(settings, embeddings=False).detect(frame)

    assert any(_iou(d, target) >= 0.3 for d in found)


def _face_in_frame(settings, height: int, frame_size: tuple[int, int]):
    """Twarz ze zdjęcia grupowego powiększona do ``height`` px, na środku szarej klatki."""
    photo = group_photo()
    (face, *_) = sorted(FaceDetector(settings, embeddings=False).detect(photo), key=lambda d: d.x0)
    pad = (face.y1 - face.y0) * 0.3
    crop = photo[
        max(0, int(face.y0 - pad)) : int(face.y1 + pad),
        max(0, int(face.x0 - pad)) : int(face.x1 + pad),
    ]
    scale = height / (face.y1 - face.y0)
    big = cv2.resize(crop, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
    width, frame_height = frame_size
    big = big[:frame_height, :width]
    frame = np.full((frame_height, width, 3), 128, np.uint8)
    y, x = (frame_height - big.shape[0]) // 2, (width - big.shape[1]) // 2
    frame[y : y + big.shape[0], x : x + big.shape[1]] = big
    x0 = x + (face.x0 - max(0, int(face.x0 - pad))) * scale
    y0 = y + (face.y0 - max(0, int(face.y0 - pad))) * scale
    target = (x0, y0, x0 + (face.x1 - face.x0) * scale, y0 + (face.y1 - face.y0) * scale)
    return frame, target


def test_close_up_face_found(settings):
    # Zbliżenie: twarz na 70% wysokości klatki 720p (przy 1920 SCRFD powiększa ją poza zakres).
    frame, target = _face_in_frame(settings, 504, (1280, 720))

    found = FaceDetector(settings, embeddings=True).detect(frame)

    assert len(found) == 1 and _iou(found[0], target) >= 0.5
    assert found[0].payload.shape == (512,)


def test_medium_face_found_in_low_resolution(settings):
    # Materiał 480×360: twarz średniej wielkości (150 px) po czterokrotnym powiększeniu.
    frame, target = _face_in_frame(settings, 150, (480, 360))

    found = FaceDetector(settings, embeddings=False).detect(frame)

    assert len(found) == 1 and _iou(found[0], target) >= 0.5


def test_face_embeddings_only_when_requested(settings):
    faces = FaceDetector(settings, embeddings=False).detect(group_photo())
    assert faces and all(f.payload is None for f in faces)


def test_embed_photo_requires_single_face(settings):
    photo = group_photo()
    with pytest.raises(ValueError, match="dokładnie jedna twarz"):
        embed_photo(settings, _jpeg(photo))
    (face, *_) = FaceDetector(settings, embeddings=False).detect(photo)
    pad = 40
    crop = photo[
        max(0, int(face.y0) - pad) : int(face.y1) + pad,
        max(0, int(face.x0) - pad) : int(face.x1) + pad,
    ]
    vector = embed_photo(settings, _jpeg(crop))
    assert vector.shape == (512,)
    assert abs(float(np.linalg.norm(vector)) - 1) < 1e-3


def test_embed_photo_rejects_garbage(settings):
    with pytest.raises(ValueError):
        embed_photo(settings, b"to nie jest obraz")


def test_embed_photo_applies_exif_orientation(settings):
    from PIL import Image

    photo = group_photo()
    (face, *_) = FaceDetector(settings, embeddings=False).detect(photo)
    crop = np.ascontiguousarray(
        photo[
            max(0, int(face.y0) - 40) : int(face.y1) + 40,
            max(0, int(face.x0) - 40) : int(face.x1) + 40,
        ]
    )
    upright_vec = embed_photo(settings, _jpeg(crop))
    # Telefon zapisuje piksele obrócone i znacznik EXIF Orientation=6 (obróć o 90° w prawo).
    rotated = Image.fromarray(np.rot90(crop[:, :, ::-1], 1).copy())
    exif = Image.Exif()
    exif[0x0112] = 6
    buf = io.BytesIO()
    rotated.save(buf, "JPEG", exif=exif.tobytes())

    vector = embed_photo(settings, buf.getvalue())

    assert float(vector @ upright_vec) > 0.8


def test_plate_found(settings):
    # T-08 (test dymny): tablica syntetyczna; pomiar czułości jest w M9.
    plates = PlateDetector(settings).detect(plate_scene())
    assert any(_iou(p, PLATE_BOX) >= 0.5 for p in plates)


def test_text_words_with_polish_letters(settings):
    (line,) = TextDetector(settings).detect(text_scene(["Grzegorz Brzęczyszczykiewicz"]))
    assert [w.payload for w in line.words] == ["Grzegorz", "Brzęczyszczykiewicz"]
    first, second = line.words
    assert first.x1 <= second.x0 + 5


def test_empty_frame_has_no_detections(settings):
    blank = np.full((720, 1280, 3), 200, np.uint8)
    assert FaceDetector(settings, embeddings=False).detect(blank) == []
    assert PlateDetector(settings).detect(blank) == []
    assert TextDetector(settings).detect(blank) == []
