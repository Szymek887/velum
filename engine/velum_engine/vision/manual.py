"""Śledzenie ręcznie zaznaczonego obiektu (WF-25): redaktor rysuje prostokąt, system go śledzi.

Używa gotowego trackera VitTrack z OpenCV (model z OpenCV Zoo). Tracker dostaje klatki
w układzie zapisu, zmniejszone do ``manual_max_side`` px dłuższego boku, a ramki wracają do
pełnej rozdzielczości. Zasada ostrożności: w klatkach z niepewnym wynikiem maska zostaje
w ostatnim pewnym położeniu, a śledzenie kończy się dopiero po 0,5 s niepewności.

Numer klatki to kolejność dekodowania (jak w analizie i renderze). Dekodowanie zaczyna się
od klatki kluczowej przed potrzebną klatką: indeks ``pts`` klatek powstaje z samego
demultipleksowania pakietów, bez dekodowania obrazu.
"""

import bisect
import math
from collections.abc import Callable, Iterator
from typing import BinaryIO, Protocol

import av
import cv2
import numpy as np

from velum_engine import models
from velum_engine.contract import Box, MediaInfo, Progress
from velum_engine.vision.settings import VisionSettings

# Długość odcinka dekodowanego naraz przy śledzeniu do tyłu (ogranicza pamięć).
BACKWARD_CHUNK_S = 2.0
# Czas niepewnego wyniku, po którym obiekt uznaje się za zgubiony.
LOST_AFTER_S = 0.5

Rect = tuple[int, int, int, int]


class Tracker(Protocol):
    def init(self, image: np.ndarray, rect: Rect) -> None: ...

    def update(self, image: np.ndarray) -> tuple[bool, Rect]: ...

    def getTrackingScore(self) -> float: ...  # noqa: N802 (nazwa z OpenCV)


TrackerFactory = Callable[[], Tracker]


def vit_tracker(settings: VisionSettings) -> TrackerFactory:
    def create() -> Tracker:
        params = cv2.TrackerVit_Params()
        params.net = str(models.tracker_path(settings.models_dir))
        return cv2.TrackerVit_create(params)

    return create


def _video_stream(container: av.container.InputContainer) -> av.video.stream.VideoStream:
    for stream in container.streams.video:
        if not stream.disposition & av.stream.Disposition.attached_pic:
            return stream
    raise ValueError("Materiał nie ma obrazu")


def frame_pts(source: BinaryIO) -> list[int]:
    """``pts`` kolejnych klatek (w kolejności wyświetlania, jak dekoder je oddaje).

    Pakiety oznaczone do odrzucenia (np. początek przed listą edycji MP4 po cięciu bez
    przekodowania) dekoder pomija, więc nie mają numeru klatki; bez ich pominięcia numery
    przesunęłyby się względem analizy i tracker zaczynałby na innej klatce."""
    source.seek(0)
    with av.open(source) as container:
        stream = _video_stream(container)
        values = [
            p.pts
            for p in container.demux(stream)
            if p.pts is not None and p.size and not p.is_discard
        ]
    source.seek(0)
    return sorted(values)


def _frames(
    source: BinaryIO, pts: list[int], first: int, last: int, scale: float
) -> Iterator[tuple[int, np.ndarray]]:
    """Klatki ``first..last`` (włącznie) jako zmniejszone obrazy BGR."""
    source.seek(0)
    with av.open(source) as container:
        stream = _video_stream(container)
        if first > 0:
            container.seek(pts[first], stream=stream, backward=True, any_frame=False)
        for frame in container.decode(stream):
            if frame.pts is None:
                continue
            index = bisect.bisect_left(pts, frame.pts)
            if index < first:
                continue
            if index > last:
                break
            image = frame.to_ndarray(format="bgr24")
            if scale != 1.0:
                size = (round(frame.width * scale), round(frame.height * scale))
                image = cv2.resize(image, size, interpolation=cv2.INTER_AREA)
            yield index, image


def _ordered(
    source: BinaryIO,
    pts: list[int],
    start: int,
    until: int,
    backward: bool,
    fps: float,
    scale: float,
) -> Iterator[tuple[int, np.ndarray]]:
    if not backward:
        yield from _frames(source, pts, start, until, scale)
        return
    chunk = max(1, math.ceil(BACKWARD_CHUNK_S * fps))
    end = start
    while end >= until:
        begin = max(until, end - chunk + 1)
        yield from reversed(list(_frames(source, pts, begin, end, scale)))
        end = begin - 1


def _to_scaled(box: Box, scale: float) -> Rect:
    return (
        round(box.x * scale),
        round(box.y * scale),
        max(1, round(box.w * scale)),
        max(1, round(box.h * scale)),
    )


def _to_full(frame: int, rect: Rect, scale: float, width: int, height: int) -> Box | None:
    x0 = max(0, math.floor(rect[0] / scale))
    y0 = max(0, math.floor(rect[1] / scale))
    x1 = min(width, math.ceil((rect[0] + rect[2]) / scale))
    y1 = min(height, math.ceil((rect[1] + rect[3]) / scale))
    if x1 <= x0 or y1 <= y0:
        return None
    return Box(frame, x0, y0, x1 - x0, y1 - y0)


def follow(
    source: BinaryIO,
    info: MediaInfo,
    start: Box,
    *,
    until: int,
    settings: VisionSettings,
    backward: bool = False,
    hold_to_end: bool = False,
    tracker_factory: TrackerFactory | None = None,
    progress: Progress | None = None,
) -> list[Box]:
    """Śledzi obiekt z ramki ``start`` do klatki ``until`` (włącznie), do przodu albo do tyłu.

    Zwraca ramki w kolejności klatek, łącznie z ``start``. Bez ``hold_to_end`` śledzenie
    kończy się po ``LOST_AFTER_S`` niepewnego wyniku; z ``hold_to_end`` maska trwa do
    ``until`` w ostatnim pewnym położeniu (redaktor zażądał zakrycia tego zakresu).
    """
    width, height = info.width or 0, info.height or 0
    fps = float(info.fps or 25)
    scale = min(1.0, settings.manual_max_side / max(width, height, 1))
    lost_after = math.ceil(LOST_AFTER_S * fps)
    total = abs(until - start.frame)
    report = progress or (lambda _value: None)
    boxes = [start]
    if total == 0:
        report(1.0)
        return boxes
    pts = frame_pts(source)
    tracker = (tracker_factory or vit_tracker(settings))()
    last_good = start
    uncertain = 0
    initialised = False
    try:
        for index, image in _ordered(source, pts, start.frame, until, backward, fps, scale):
            if not initialised:
                if index != start.frame:
                    raise ValueError("Nie udało się odczytać klatki początkowej")
                tracker.init(image, _to_scaled(start, scale))
                initialised = True
                continue
            ok, rect = tracker.update(image)
            score = float(tracker.getTrackingScore())
            box = _to_full(index, tuple(int(v) for v in rect), scale, width, height)
            if ok and score >= settings.manual_min_score and box is not None:
                last_good, uncertain = box, 0
                boxes.append(box)
            else:
                uncertain += 1
                if not hold_to_end and uncertain > lost_after:
                    break
                boxes.append(Box(index, last_good.x, last_good.y, last_good.w, last_good.h))
            report(min(len(boxes) - 1, total) / total)
    finally:
        source.seek(0)
    report(1.0)
    return sorted(boxes, key=lambda b: b.frame)
