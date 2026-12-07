"""Śledzenie obiektów między klatkami (WF-13): ByteTrack z wypełnianiem luk do 1 s.

Zasada ostrożności: każda detekcja powyżej progu trafia do maski, także gdy ByteTrack jej
nie potwierdził (pierwsza klatka nowego obiektu dostaje ``tracker_id = -1``). Taka detekcja
dołącza do ścieżki, która w sąsiedniej analizowanej klatce leży w tym samym miejscu, albo
staje się osobną ścieżką.
"""

import math
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import supervision as sv
from trackers import ByteTrackTracker

from velum_engine.contract import Box
from velum_engine.vision.geometry import Detection, to_box

# Najmniejsze pokrycie, przy którym niepotwierdzona detekcja dołącza do sąsiedniej ścieżki.
ATTACH_IOU = 0.3
# Czas życia zgubionej ścieżki: 1 s wyrażona w klatkach przy 30 kl/s (jednostka biblioteki).
LOST_TRACK_BUFFER_30FPS = 30


@dataclass
class TrackedObject:
    boxes: list[Box]
    scores: list[float]
    samples: list[Any] = field(default_factory=list)


def _iou(a: Detection, b: Detection) -> float:
    w = min(a.x1, b.x1) - max(a.x0, b.x0)
    h = min(a.y1, b.y1) - max(a.y0, b.y0)
    if w <= 0 or h <= 0:
        return 0.0
    inter = w * h
    union = (a.x1 - a.x0) * (a.y1 - a.y0) + (b.x1 - b.x0) * (b.y1 - b.y0) - inter
    return inter / union if union > 0 else 0.0


def _lerp(a: Detection, b: Detection, t: float) -> Detection:
    return Detection(
        a.x0 + (b.x0 - a.x0) * t,
        a.y0 + (b.y0 - a.y0) * t,
        a.x1 + (b.x1 - a.x1) * t,
        a.y1 + (b.y1 - a.y1) * t,
        min(a.score, b.score),
    )


class ObjectTracker:
    """Ścieżki obiektów jednej kategorii; ramki w układzie zapisu klatki."""

    def __init__(
        self,
        fps: float,
        width: int,
        height: int,
        *,
        threshold: float,
        stride: int = 1,
        keep_samples: int = 0,
    ) -> None:
        self.width, self.height = width, height
        self.stride = max(stride, 1)
        self.keep_samples = keep_samples
        # Luka do 1 s (WF-13), liczona w klatkach materiału.
        self.max_gap = math.ceil(fps) + self.stride
        self._tracker = ByteTrackTracker(
            # trackers liczy bufor w klatkach przy 30 kl/s i sam przelicza go na frame_rate,
            # więc 30 oznacza 1 s niezależnie od fps i stride.
            lost_track_buffer=LOST_TRACK_BUFFER_30FPS,
            frame_rate=fps / self.stride,
            track_activation_threshold=threshold,
            high_conf_det_threshold=threshold,
            minimum_consecutive_frames=1,
        )
        self._tracks: dict[int, list[tuple[int, Detection]]] = defaultdict(list)
        self._loose: list[tuple[int, Detection]] = []

    def update(self, frame: int, detections: list[Detection]) -> None:
        if detections:
            xyxy = np.array([[d.x0, d.y0, d.x1, d.y1] for d in detections], dtype=float)
            confidence = np.array([d.score for d in detections], dtype=float)
        else:
            xyxy, confidence = np.empty((0, 4)), np.empty(0)
        out = self._tracker.update(
            sv.Detections(
                xyxy=xyxy, confidence=confidence, data={"idx": np.arange(len(detections))}
            )
        )
        assigned: set[int] = set()
        for idx, track_id in zip(out.data.get("idx", []), out.tracker_id, strict=True):
            if track_id >= 0:
                self._tracks[int(track_id)].append((frame, detections[int(idx)]))
                assigned.add(int(idx))
        # Detekcje bez potwierdzonej ścieżki też muszą zostać zamaskowane.
        self._loose.extend((frame, d) for i, d in enumerate(detections) if i not in assigned)

    def _attach_loose(self) -> list[list[tuple[int, Detection]]]:
        tracks = [sorted(t, key=lambda item: item[0]) for t in self._tracks.values()]
        # Indeks klatka -> detekcje ścieżek, żeby szukać tylko w sąsiednich klatkach.
        by_frame: dict[int, list[tuple[int, Detection]]] = defaultdict(list)
        frames_of: list[set[int]] = []
        for i, track in enumerate(tracks):
            frames_of.append({f for f, _ in track})
            for f, det in track:
                by_frame[f].append((i, det))
        alone: list[list[tuple[int, Detection]]] = []
        for frame, det in self._loose:
            best, best_iou = None, ATTACH_IOU
            for f in range(frame - self.stride, frame + self.stride + 1):
                for i, other in by_frame.get(f, ()):
                    if frame in frames_of[i]:
                        continue
                    iou = _iou(det, other)
                    if iou >= best_iou:
                        best, best_iou = i, iou
            if best is None:
                alone.append([(frame, det)])
            else:
                tracks[best].append((frame, det))
                frames_of[best].add(frame)
                by_frame[frame].append((best, det))
        for track in tracks:
            track.sort(key=lambda item: item[0])
        return tracks + alone

    def _boxes(self, observed: list[tuple[int, Detection]], frame_count: int) -> list[Box]:
        dets: dict[int, Detection] = {}
        for (fa, a), (fb, b) in zip(observed, observed[1:], strict=False):
            dets[fa] = a
            if fb - fa <= self.max_gap:
                for f in range(fa + 1, fb):
                    dets[f] = _lerp(a, b, (f - fa) / (fb - fa))
        dets[observed[-1][0]] = observed[-1][1]
        # Klatki między próbkami (stride > 1) przed początkiem i po końcu ścieżki.
        first, last = observed[0], observed[-1]
        for f in range(max(0, first[0] - self.stride + 1), first[0]):
            dets.setdefault(f, first[1])
        for f in range(last[0] + 1, min(frame_count, last[0] + self.stride)):
            dets.setdefault(f, last[1])
        boxes = [to_box(d, f, self.width, self.height) for f, d in sorted(dets.items())]
        return [b for b in boxes if b is not None]

    def finish(self, frame_count: int) -> list[TrackedObject]:
        objects = []
        for observed in self._attach_loose():
            boxes = self._boxes(observed, frame_count)
            if not boxes:
                continue
            ranked = sorted(
                (d for _, d in observed if d.payload is not None),
                key=lambda d: d.score,
                reverse=True,
            )
            samples = [d.payload for d in ranked[: self.keep_samples]]
            objects.append(TrackedObject(boxes, [d.score for _, d in observed], samples))
        return objects
