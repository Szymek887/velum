"""Analiza i render na prawdziwych modelach: T-05 (reporter), T-06 (zasłonięcie), obrót,
tekst z danymi osobowymi i tablica. Materiał powstaje ze zdjęcia grupowego InsightFace."""

import io
from dataclasses import replace

import av
import cv2
import numpy as np
import pytest

from tests.assets import PLATE_BOX, group_photo, plate_scene, text_scene
from velum_engine.analyzers import NullAudioAnalyzer
from velum_engine.contract import (
    AudioRedaction,
    Category,
    JobConfig,
    Language,
    MaskStyle,
    ReporterProfile,
    TrackCategory,
)
from velum_engine.media import probe
from velum_engine.pipeline import analyze, render
from velum_engine.testing import make_media
from velum_engine.vision.analyzer import VisionAnalyzer
from velum_engine.vision.faces import FaceDetector
from velum_engine.vision.geometry import upright
from velum_engine.vision.settings import VisionSettings
from velum_engine.vision.text import TextDetector

pytestmark = pytest.mark.models

W, H, FRAMES, SHIFT = 1280, 720, 50, 2
OCCLUDED = range(20, 32)  # 0,5 s przy 25 kl/s


def _scaled_photo() -> np.ndarray:
    photo = group_photo()
    scale = H / photo.shape[0]
    return cv2.resize(photo, (round(photo.shape[1] * scale), H), interpolation=cv2.INTER_AREA)


@pytest.fixture(scope="module")
def settings(models_dir) -> VisionSettings:
    return VisionSettings(models_dir=models_dir)


@pytest.fixture(scope="module")
def scene(settings):
    """Twarze na zdjęciu (posortowane od lewej) i klatki materiału w orientacji wyświetlania."""
    photo = _scaled_photo()
    faces = sorted(FaceDetector(settings, embeddings=False).detect(photo), key=lambda f: f.x0)
    assert len(faces) == 6
    occluder = faces[1]

    def frame(i: int) -> np.ndarray:
        canvas = np.full((H, W, 3), 128, np.uint8)
        x = 40 + SHIFT * i
        canvas[:, x : x + photo.shape[1]] = photo
        if i in OCCLUDED:  # „słup” zasłania twarz nr 1
            x0, x1 = int(occluder.x0) - 10 + x, int(occluder.x1) + 10 + x
            canvas[:, x0:x1] = 90
        return canvas

    return faces, frame


def _boxes_at(faces, i: int) -> list[tuple[int, int, int, int]]:
    x = 40 + SHIFT * i
    return [(int(f.x0) + x, int(f.y0), int(f.x1) + x, int(f.y1)) for f in faces]


def _profile(settings) -> ReporterProfile:
    """Profil z 3 wariantów twarzy nr 0: odbicie lustrzane, ciemniej, mniejsze zdjęcie."""
    detector = FaceDetector(settings, embeddings=True)
    photo = group_photo()
    (first, *_) = sorted(detector.detect(photo), key=lambda f: f.x0)
    cx = (first.x0 + first.x1) / 2
    variants = [
        (photo[:, ::-1].copy(), photo.shape[1] - cx),
        (np.clip(photo.astype(np.float32) * 0.7, 0, 255).astype(np.uint8), cx),
        (cv2.resize(photo, None, fx=0.6, fy=0.6, interpolation=cv2.INTER_AREA), cx * 0.6),
    ]
    vectors = []
    for img, x in variants:
        found = detector.detect(img)
        vectors.append(min(found, key=lambda f: abs((f.x0 + f.x1) / 2 - x)).payload)
    return ReporterProfile(1, np.stack(vectors))


def _config(*categories: Category, reporters=()) -> JobConfig:
    return JobConfig(
        categories=frozenset(categories),
        text_strict_mode=False,
        language=Language.PL,
        reporter_ids=tuple(r.id for r in reporters),
        mask_style=MaskStyle.WYPELNIENIE,
        audio_redaction=AudioRedaction.BIP,
        reporters=tuple(reporters),
    )


def _process(settings, frames, config, *, rotation: int = 0, width=W, height=H):
    src = io.BytesIO()
    make_media(
        src,
        width=width,
        height=height,
        frames=len(frames),
        audio=None,
        rotation=rotation,
        pattern=lambda i: frames[i][:, :, ::-1],  # make_media przyjmuje RGB
    )
    info = probe(src)
    result = analyze(
        src,
        info,
        config,
        video=VisionAnalyzer(settings),
        audio=NullAudioAnalyzer(),
        progress=lambda v: None,
    )
    dst = _tmp_path / f"out_{rotation}_{width}x{height}.mp4"
    render(
        src,
        info,
        result.tracks,
        MaskStyle.WYPELNIENIE,
        dst,
        preset="ultrafast",
        progress=lambda v: None,
    )
    return result, _luma(src), _luma(dst.open("rb"))


def _luma(f) -> list[np.ndarray]:
    f.seek(0)
    with av.open(f) as c:
        return [
            fr.to_ndarray(format="yuv420p")[: fr.height].astype(int) for fr in c.decode(video=0)
        ]


_tmp_path = None


@pytest.fixture(scope="module", autouse=True)
def _tmp(tmp_path_factory):
    global _tmp_path
    _tmp_path = tmp_path_factory.mktemp("e2e")


@pytest.fixture(scope="module")
def faces_run(settings, scene):
    faces, frame = scene
    frames = [frame(i) for i in range(FRAMES)]
    profile = _profile(settings)
    return faces, _process(settings, frames, _config(Category.TWARZE, reporters=[profile]))


def _center(box, shrink: float = 0.25):
    x0, y0, x1, y1 = box
    dx, dy = (x1 - x0) * shrink, (y1 - y0) * shrink
    return slice(int(y0 + dy), int(y1 - dy)), slice(int(x0 + dx), int(x1 - dx))


def test_reporter_unmasked_others_masked(faces_run):
    # T-05: reporter (twarz nr 0) bez maski, 5 pozostałych osób zamaskowanych.
    faces, (result, source, output) = faces_run
    reporters = [t for t in result.tracks if t.is_reporter]
    assert reporters and all(not t.enabled for t in reporters)
    for i in range(FRAMES):
        boxes = _boxes_at(faces, i)
        ys, xs = _center(boxes[0])
        assert np.abs(output[i][ys, xs] - source[i][ys, xs]).mean() < 6, f"klatka {i}"
        for n, box in enumerate(boxes[1:], start=1):
            if n == 1 and i in OCCLUDED:
                continue
            ys, xs = _center(box)
            assert np.abs(output[i][ys, xs] - 16).max() <= 3, f"klatka {i}, twarz {n}"


def test_occluded_face_mask_continuous(faces_run):
    # T-06: twarz za słupem przez 0,5 s ma ciągłą maskę i nie jest odsłonięta po wyjściu.
    faces, (result, _source, output) = faces_run
    for i in [*OCCLUDED, OCCLUDED.stop]:
        ys, xs = _center(_boxes_at(faces, i)[1])
        assert np.abs(output[i][ys, xs] - 16).max() <= 3, f"klatka {i}"


def test_rotated_phone_video_masked(settings, scene):
    # Telefon w pionie: piksele zapisane bokiem, obrót 90° przy wyświetlaniu.
    faces, frame = scene
    shown = [frame(i) for i in range(6)]
    stored = [np.ascontiguousarray(np.rot90(f, -1)) for f in shown]

    _result, _source, output = _process(
        settings, stored, _config(Category.TWARZE), rotation=90, width=H, height=W
    )

    for i, luma in enumerate(output):
        view = upright(luma, 90)
        for box in _boxes_at(faces, i):
            ys, xs = _center(box)
            assert np.abs(view[ys, xs] - 16).max() <= 3, f"klatka {i}"


def test_text_and_plate_masked(settings):
    text = text_scene(["PESEL 44051401359"])
    plate = plate_scene()
    frames = [text] * 3 + [plate] * 3
    (line,) = TextDetector(settings).detect(text)
    label, number = line.words

    # Syntetyczna tablica dostaje od modelu ok. 0,26 przed kompresją i 0,23 po niej.
    lenient = replace(settings, plate_threshold=0.15)
    result, _source, output = _process(
        lenient, frames, _config(Category.TEKST), width=1920, height=1080
    )

    assert {t.category for t in result.tracks} == {TrackCategory.TEKST, TrackCategory.TABLICA}
    for i in range(3):
        ys, xs = _center((number.x0, number.y0, number.x1, number.y1))
        assert np.abs(output[i][ys, xs] - 16).max() <= 3
        ys, xs = _center((label.x0, label.y0, label.x1, label.y1))
        assert output[i][ys, xs].max() > 100  # słowo „PESEL” nie jest maskowane
    for i in range(3, 6):
        ys, xs = _center(PLATE_BOX)
        assert np.abs(output[i][ys, xs] - 16).max() <= 3
