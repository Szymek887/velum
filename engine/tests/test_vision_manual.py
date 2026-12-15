"""Śledzenie ręcznie zaznaczonego obiektu (WF-25): tracker VitTrack i zasada ostrożności."""

import io
from fractions import Fraction

import av
import numpy as np
import pytest

from velum_engine.contract import Box
from velum_engine.media import probe
from velum_engine.testing import make_media
from velum_engine.vision.manual import follow
from velum_engine.vision.settings import VisionSettings

W, H, SIDE = 1280, 720, 80
TEXTURE = np.random.default_rng(7).integers(0, 255, (SIDE, SIDE, 3), dtype=np.uint8)


def _truth(i: int, *, visible_until: int | None) -> Box | None:
    if visible_until is not None and i > visible_until:
        return None
    return Box(i, 100 + 8 * i, 300, SIDE, SIDE)


def _media(frames: int = 50, visible_until: int | None = None) -> io.BytesIO:
    def pattern(i: int) -> np.ndarray:
        rgb = np.full((H, W, 3), 96, np.uint8)
        box = _truth(i, visible_until=visible_until)
        if box is not None:
            rgb[box.y : box.y + SIDE, box.x : box.x + SIDE] = TEXTURE
        return rgb

    buf = io.BytesIO()
    make_media(buf, width=W, height=H, frames=frames, pattern=pattern, audio=None)
    buf.seek(0)
    return buf


def _iou(a: Box, b: Box) -> float:
    ix = max(0, min(a.x + a.w, b.x + b.w) - max(a.x, b.x))
    iy = max(0, min(a.y + a.h, b.y + b.h) - max(a.y, b.y))
    inter = ix * iy
    return inter / (a.w * a.h + b.w * b.h - inter)


class ScriptedTracker:
    """Atrapa trackera: zwraca kolejne ramki i wyniki ze scenariusza (w pikselach wejścia)."""

    def __init__(self, script: list[tuple[tuple[int, int, int, int], float]]) -> None:
        self.script = list(script)
        self.inits: list[tuple[int, int, int, int]] = []
        self._score = 1.0

    def init(self, image: np.ndarray, rect: tuple[int, int, int, int]) -> None:
        self.inits.append(rect)

    def update(self, image: np.ndarray) -> tuple[bool, tuple[int, int, int, int]]:
        rect, self._score = self.script.pop(0) if self.script else ((0, 0, 1, 1), 0.0)
        return self._score >= 0.3, rect

    def getTrackingScore(self) -> float:  # noqa: N802 (nazwa z OpenCV)
        return self._score


def _settings(models_dir) -> VisionSettings:
    return VisionSettings(models_dir=models_dir)


@pytest.mark.models
def test_follow_tracks_moving_object(models_dir):
    source = _media()
    info = probe(source)

    boxes = follow(
        source, info, _truth(5, visible_until=None), until=45, settings=_settings(models_dir)
    )

    assert [b.frame for b in boxes] == list(range(5, 46))
    assert min(_iou(b, _truth(b.frame, visible_until=None)) for b in boxes) >= 0.5


@pytest.mark.models
def test_follow_stops_when_object_disappears(models_dir):
    source = _media(visible_until=20)
    info = probe(source)

    boxes = follow(
        source, info, _truth(0, visible_until=20), until=49, settings=_settings(models_dir)
    )

    # Do zniknięcia obiektu plus najwyżej 0,5 s (13 klatek przy 25 kl/s) w ostatnim położeniu.
    assert 20 <= boxes[-1].frame <= 20 + 13
    assert boxes[-1].frame < 49


@pytest.mark.models
def test_follow_backward(models_dir):
    source = _media()
    info = probe(source)

    boxes = follow(
        source,
        info,
        _truth(40, visible_until=None),
        until=10,
        backward=True,
        settings=_settings(models_dir),
    )

    assert [b.frame for b in boxes] == list(range(10, 41))
    assert min(_iou(b, _truth(b.frame, visible_until=None)) for b in boxes) >= 0.5


def test_low_score_keeps_last_confident_box(tmp_path):
    source = _media(frames=30)
    info = probe(source)
    # Tracker dostaje klatki zmniejszone do 640 px (o połowę), więc ramki atrapy są
    # w pikselach zmniejszonej klatki.
    script = [((60, 150, 40, 40), 0.9), ((200, 10, 40, 40), 0.1), ((64, 150, 40, 40), 0.8)]
    tracker = ScriptedTracker(script)

    boxes = follow(
        source,
        info,
        Box(0, 100, 300, 80, 80),
        until=3,
        settings=VisionSettings(models_dir=tmp_path),
        tracker_factory=lambda: tracker,
    )

    assert tracker.inits == [(50, 150, 40, 40)]
    assert boxes == [
        Box(0, 100, 300, 80, 80),
        Box(1, 120, 300, 80, 80),
        Box(2, 120, 300, 80, 80),  # niepewny wynik: maska zostaje w ostatnim pewnym miejscu
        Box(3, 128, 300, 80, 80),
    ]


def test_hold_to_end_keeps_last_box(tmp_path):
    source = _media(frames=40)
    info = probe(source)
    tracker = ScriptedTracker([((60, 150, 40, 40), 0.9)])  # potem już tylko zgubienie

    boxes = follow(
        source,
        info,
        Box(0, 100, 300, 80, 80),
        until=39,
        hold_to_end=True,
        settings=VisionSettings(models_dir=tmp_path),
        tracker_factory=lambda: tracker,
    )

    assert [b.frame for b in boxes] == list(range(40))
    assert all(b == Box(b.frame, 120, 300, 80, 80) for b in boxes[1:])


def test_lost_object_stops_after_half_second(tmp_path):
    source = _media(frames=40)
    info = probe(source)
    tracker = ScriptedTracker([((60, 150, 40, 40), 0.9)])

    boxes = follow(
        source,
        info,
        Box(0, 100, 300, 80, 80),
        until=39,
        settings=VisionSettings(models_dir=tmp_path),
        tracker_factory=lambda: tracker,
    )

    # Klatka 1 pewna, potem 13 klatek (0,5 s przy 25 kl/s) w ostatnim położeniu.
    assert [b.frame for b in boxes] == list(range(0, 15))


def test_follow_respects_until_and_reports_progress(tmp_path):
    source = _media(frames=30)
    info = probe(source)
    tracker = ScriptedTracker([((60 + i, 150, 40, 40), 0.9) for i in range(30)])
    reports: list[float] = []

    boxes = follow(
        source,
        info,
        Box(10, 100, 300, 80, 80),
        until=14,
        settings=VisionSettings(models_dir=tmp_path),
        tracker_factory=lambda: tracker,
        progress=reports.append,
    )

    assert [b.frame for b in boxes] == list(range(10, 15))
    assert reports and reports == sorted(reports) and reports[-1] == 1.0


def test_boxes_clipped_to_frame(tmp_path):
    source = _media(frames=5)
    info = probe(source)
    tracker = ScriptedTracker([((620, 340, 40, 40), 0.9)])

    boxes = follow(
        source,
        info,
        Box(0, 1200, 640, 80, 80),
        until=1,
        settings=VisionSettings(models_dir=tmp_path),
        tracker_factory=lambda: tracker,
    )

    assert boxes[1] == Box(1, 1240, 680, 40, 40)


class RecordingTracker:
    """Atrapa trackera zapisująca jasność klatek, które dostaje (numer klatki w obrazie)."""

    def __init__(self) -> None:
        self.seen: list[int] = []

    def init(self, image: np.ndarray, rect: tuple[int, int, int, int]) -> None:
        self.seen.append(round(float(image.mean()) / 10))

    def update(self, image: np.ndarray) -> tuple[bool, tuple[int, int, int, int]]:
        self.seen.append(round(float(image.mean()) / 10))
        return True, (0, 0, 8, 8)

    def getTrackingScore(self) -> float:  # noqa: N802 (nazwa z OpenCV)
        return 1.0


def _edit_list_media(frames: int = 20, skipped: int = 4) -> io.BytesIO:
    """MP4 z listą edycji: pierwsze ``skipped`` pakietów ma ujemny ``pts`` i dekoder je pomija
    (jak po cięciu bez przekodowania). Klatka analizy ``k`` ma jasność ``(k + skipped) * 10``."""
    buf = io.BytesIO()
    with av.open(buf, "w", format="mp4") as out:
        stream = out.add_stream("libx264", rate=25)
        stream.width, stream.height, stream.pix_fmt = 64, 48, "yuv420p"
        stream.codec_context.gop_size = 5
        for i in range(frames):
            frame = av.VideoFrame.from_ndarray(np.full((48, 64, 3), i * 10, np.uint8), "rgb24")
            frame.pts, frame.time_base = i - skipped, Fraction(1, 25)
            for packet in stream.encode(frame):
                out.mux(packet)
        for packet in stream.encode():
            out.mux(packet)
    buf.seek(0)
    return buf


@pytest.mark.parametrize("start", [0, 7], ids=["od-poczatku", "z-przewinieciem"])
def test_follow_skips_discarded_packets(tmp_path, start):
    """Numer klatki śledzenia zgadza się z numerem klatki analizy także przy liście edycji."""
    source = _edit_list_media()
    info = probe(source)
    tracker = RecordingTracker()

    follow(
        source,
        info,
        Box(start, 10, 10, 20, 20),
        until=start + 3,
        settings=VisionSettings(models_dir=tmp_path),
        tracker_factory=lambda: tracker,
    )

    assert tracker.seen == [start + 4 + i for i in range(4)]
