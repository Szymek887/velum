"""Śledzenie obiektów między klatkami (WF-13): ByteTrack z wypełnianiem luk do 1 s.

Zasada ostrożności:

- Każda detekcja powyżej progu trafia do maski, także gdy ByteTrack jej nie potwierdził
  (pierwsza klatka nowego obiektu dostaje ``tracker_id = -1``). Taka detekcja dołącza do
  ścieżki, która w sąsiedniej analizowanej klatce leży w tym samym miejscu, albo staje się
  osobną ścieżką.
- Ścieżka nie łączy dwóch osób. Przy ``same_identity`` (wektory twarzy w ``payload``) numer
  ByteTracka dzieli się na odcinki, gdy wektor nowej detekcji nie pasuje do ostatnich wektorów
  odcinka; rozpoznanie reportera działa potem na każdym odcinku osobno.
- Ścieżka, która kończy się, i ścieżka, która w ciągu 1 s zaczyna się w pobliżu (przy
  ``words``: z podobnym tekstem), są łączone „mostem”: ramki w luce są interpolowane
  i dopisywane do obu. Most jest więc zamaskowany, o ile choć jedna z nich jest maskowana
  (np. obiekt zatrzymał się, gdy detektor go zgubił, i ByteTrack założył nową ścieżkę).
- Przy ``words`` ``payload`` detekcji to ``Word``: odczytany tekst i znacznik „słowo z danymi
  osobowymi”. Ścieżka jest oznaczona, gdy choć jedna jej detekcja go ma: OCR, który czyta
  słowo poprawnie tylko w części klatek, nie odsłania go w pozostałych. Ścieżka nie łączy
  jednak różnych słów: napisy dialogowe pojawiają się ciągle w tym samym miejscu, więc bez
  podziału jedno nazwisko w napisie maskowałoby każde późniejsze słowo w tym miejscu. Numer
  ByteTracka dzieli się na odcinki, gdy tekst nie przypomina żadnego z ostatnich odczytów
  odcinka (``SAME_TEXT``); pomyłki OCR w tym samym słowie zostają w jednym odcinku.
"""

import heapq
import itertools
import math
from collections import defaultdict, deque
from dataclasses import dataclass, field, replace
from difflib import SequenceMatcher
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
# Tyle ostatnich wektorów odcinka służy do sprawdzenia, czy nowa detekcja to ta sama osoba.
RECENT_SAMPLES = 5
# Most łączy końce ścieżek, których środki dzieli najwyżej tyle największych boków ramki.
BRIDGE_DISTANCE = 2.0
# Najmniejsze podobieństwo tekstu (0–1) do któregoś z ostatnich odczytów odcinka, przy którym
# słowo należy do tego odcinka. Pomyłki OCR w jednym słowie mają zwykle 0,5–0,97 („Kesklinn”
# i „Keskiinn” 0,88, „VOA” i „V” 0,5), różne słowa zwykle poniżej 0,5 („came” i „the” 0,29).
# Remis łączy: nadmiarowa maska jest bezpieczniejsza niż odsłonięte nazwisko.
SAME_TEXT = 0.5
_TEXT_EDGES = " ,;:!?\"'„”«».·-"


@dataclass(frozen=True)
class Word:
    """Słowo z kadru: odczytany tekst i czy należy do danych osobowych."""

    text: str
    pii: bool


def _text_key(text: str) -> str:
    return text.strip(_TEXT_EDGES).casefold()


def _similar(a: str, b: str) -> float:
    if not a or not b:
        return 1.0  # sama interpunkcja: brak podstaw do podziału
    return SequenceMatcher(None, a, b).ratio()


@dataclass
class TrackedObject:
    boxes: list[Box]
    scores: list[float]
    samples: list[Any] = field(default_factory=list)
    flagged: bool = False


@dataclass
class _Segment:
    """Odcinek ścieżki jednej osoby albo jednego słowa; detekcje bez ``payload``, żeby nie
    trzymać wektorów."""

    observed: list[tuple[int, Detection]] = field(default_factory=list)
    frames: set[int] = field(default_factory=set)
    # Najlepsze próbki: kopiec (pewność, kolejność, payload) o rozmiarze ``keep_samples``.
    best: list[tuple[float, int, Any]] = field(default_factory=list)
    recent: deque = field(default_factory=lambda: deque(maxlen=RECENT_SAMPLES))
    flagged: bool = False


def _iou(a: Detection, b: Detection) -> float:
    w = min(a.x1, b.x1) - max(a.x0, b.x0)
    h = min(a.y1, b.y1) - max(a.y0, b.y0)
    if w <= 0 or h <= 0:
        return 0.0
    inter = w * h
    union = (a.x1 - a.x0) * (a.y1 - a.y0) + (b.x1 - b.x0) * (b.y1 - b.y0) - inter
    return inter / union if union > 0 else 0.0


def _near(a: Detection, b: Detection) -> bool:
    size = max(a.x1 - a.x0, a.y1 - a.y0, b.x1 - b.x0, b.y1 - b.y0)
    dx = (a.x0 + a.x1 - b.x0 - b.x1) / 2
    dy = (a.y0 + a.y1 - b.y0 - b.y1) / 2
    return math.hypot(dx, dy) <= BRIDGE_DISTANCE * size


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
        same_identity: float | None = None,
        words: bool = False,
    ) -> None:
        self.width, self.height = width, height
        self.stride = max(stride, 1)
        self.keep_samples = keep_samples
        self.same_identity = same_identity
        self.words = words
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
        self._segments: list[_Segment] = []
        self._current: dict[int, _Segment] = {}  # numer ByteTracka -> bieżący odcinek
        self._loose: list[tuple[int, Detection]] = []
        self._seq = itertools.count()

    def _fits(self, segment: _Segment, payload: Any) -> bool:
        """Czy detekcja z ``payload`` (wektor twarzy albo ``Word``) pasuje do odcinka."""
        if payload is None or not segment.recent:
            return True
        if self.words:
            key = _text_key(payload.text)
            return max(_similar(r, key) for r in segment.recent) >= SAME_TEXT
        if self.same_identity is None:
            return True
        vector = np.asarray(payload, np.float32)
        return max(float(np.dot(r, vector)) for r in segment.recent) >= self.same_identity

    def _add(self, segment: _Segment, frame: int, det: Detection) -> None:
        segment.observed.append((frame, replace(det, payload=None)))
        segment.frames.add(frame)
        if self.words:
            segment.flagged = segment.flagged or det.payload.pii
            segment.recent.append(_text_key(det.payload.text))
            return
        if det.payload is None:
            return
        if self.keep_samples:
            item = (det.score, next(self._seq), det.payload)
            if len(segment.best) < self.keep_samples:
                heapq.heappush(segment.best, item)
            else:
                heapq.heappushpop(segment.best, item)
        if self.same_identity is not None:
            segment.recent.append(det.payload)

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
            if track_id < 0:
                continue
            det = detections[int(idx)]
            segment = self._current.get(int(track_id))
            if segment is None or not self._fits(segment, det.payload):
                # Inna osoba albo inne słowo pod tym samym numerem: nowy odcinek.
                segment = _Segment()
                self._segments.append(segment)
                self._current[int(track_id)] = segment
            self._add(segment, frame, det)
            assigned.add(int(idx))
        # Detekcje bez potwierdzonej ścieżki też muszą zostać zamaskowane.
        self._loose.extend((frame, d) for i, d in enumerate(detections) if i not in assigned)

    def _attach_loose(self) -> list[_Segment]:
        segments = self._segments
        # Indeks klatka -> detekcje odcinków, żeby szukać tylko w sąsiednich klatkach.
        by_frame: dict[int, list[tuple[_Segment, Detection]]] = defaultdict(list)
        for segment in segments:
            for f, det in segment.observed:
                by_frame[f].append((segment, det))
        alone: list[_Segment] = []
        for frame, det in self._loose:
            best, best_iou = None, ATTACH_IOU
            for f in range(frame - self.stride, frame + self.stride + 1):
                for segment, other in by_frame.get(f, ()):
                    if frame in segment.frames or not self._fits(segment, det.payload):
                        continue
                    iou = _iou(det, other)
                    if iou >= best_iou:
                        best, best_iou = segment, iou
            if best is None:
                best = _Segment()
                alone.append(best)
            self._add(best, frame, det)
            by_frame[frame].append((best, det))
        result = segments + alone
        for segment in result:
            segment.observed.sort(key=lambda item: item[0])
        return result

    def _boxes(self, observed: list[tuple[int, Detection]], frame_count: int) -> dict[int, Box]:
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
        return self._clip(dets)

    def _clip(self, dets: dict[int, Detection]) -> dict[int, Box]:
        boxes = {f: to_box(d, f, self.width, self.height) for f, d in dets.items()}
        return {f: b for f, b in boxes.items() if b is not None}

    def _same_word(self, a: _Segment, b: _Segment) -> bool:
        """Czy dwa odcinki słów mogą być tym samym słowem (zawsze, gdy to nie słowa).

        Most między różnymi słowami w tym samym miejscu (napis dialogowy) przeniósłby maskę
        nazwiska na słowa wyświetlane w luce.
        """
        if not self.words or not a.recent or not b.recent:
            return True
        return max(_similar(x, y) for x in a.recent for y in b.recent) >= SAME_TEXT

    def _bridge(self, segments: list[_Segment], boxes: list[dict[int, Box]]) -> None:
        """Wypełnia luki do 1 s między końcem jednej ścieżki a początkiem pobliskiej."""
        starts: dict[int, list[int]] = defaultdict(list)
        for i, segment in enumerate(segments):
            starts[segment.observed[0][0]].append(i)
        for i, segment in enumerate(segments):
            fa, a = segment.observed[-1]
            for fb in range(fa + 2, fa + self.max_gap + 1):
                for j in starts.get(fb, ()):
                    b = segments[j].observed[0][1]
                    if j == i or not _near(a, b) or not self._same_word(segment, segments[j]):
                        continue
                    gap = {f: _lerp(a, b, (f - fa) / (fb - fa)) for f in range(fa + 1, fb)}
                    for f, box in self._clip(gap).items():
                        boxes[i].setdefault(f, box)
                        boxes[j].setdefault(f, box)

    def finish(self, frame_count: int) -> list[TrackedObject]:
        segments = [s for s in self._attach_loose() if s.observed]
        boxes = [self._boxes(s.observed, frame_count) for s in segments]
        self._bridge(segments, boxes)
        objects = []
        for segment, by_frame in zip(segments, boxes, strict=True):
            if not by_frame:
                continue
            samples = [p for _, _, p in sorted(segment.best, reverse=True)]
            objects.append(
                TrackedObject(
                    [by_frame[f] for f in sorted(by_frame)],
                    [d.score for _, d in segment.observed],
                    samples,
                    segment.flagged,
                )
            )
        return objects
