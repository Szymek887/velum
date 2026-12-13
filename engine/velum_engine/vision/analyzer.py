"""Analizator obrazu (M4): detektory wybranych kategorii, śledzenie i rozpoznanie reportera.

Implementuje ``VideoAnalyzer`` z M3. Kategoria wyłączona w konfiguracji nie jest
analizowana, a jej detektor nie jest nawet tworzony (rozdz. 7.2). Tablice są maskowane
zawsze, gdy włączona jest kategoria „Tekst” (rozdz. 1.4), a tekst tylko we fragmentach
z danymi osobowymi albo w całości w trybie ścisłym (WF-16).
"""

from collections.abc import Callable
from dataclasses import replace
from typing import Any, Protocol

import numpy as np

from velum_engine.contract import (
    Category,
    JobConfig,
    MediaInfo,
    Track,
    TrackCategory,
    TrackSource,
)
from velum_engine.pii import clear_cache, pii_words
from velum_engine.vision.geometry import Detection, to_stored, upright
from velum_engine.vision.reporters import match
from velum_engine.vision.settings import VisionSettings
from velum_engine.vision.text import blocks
from velum_engine.vision.tracking import ObjectTracker, TrackedObject, Word

# Gdy plik nie podaje liczby klatek na sekundę, śledzenie zakłada typową wartość.
DEFAULT_FPS = 25.0


class Detector(Protocol):
    def detect(self, bgr: np.ndarray) -> list[Any]: ...


def _default_faces(settings: VisionSettings) -> Callable[[bool], Detector]:
    def make(embeddings: bool) -> Detector:
        from velum_engine.vision.faces import FaceDetector

        return FaceDetector(settings, embeddings=embeddings)

    return make


def _default_plates(settings: VisionSettings) -> Callable[[], Detector]:
    def make() -> Detector:
        from velum_engine.vision.plates import PlateDetector

        return PlateDetector(settings)

    return make


def _default_text(settings: VisionSettings) -> Callable[[], Detector]:
    def make() -> Detector:
        from velum_engine.vision.text import TextDetector

        return TextDetector(settings)

    return make


class VisionAnalyzer:
    def __init__(
        self,
        settings: VisionSettings,
        *,
        faces: Callable[[bool], Detector] | None = None,
        plates: Callable[[], Detector] | None = None,
        text: Callable[[], Detector] | None = None,
    ) -> None:
        self.settings = settings
        self._factories: dict[str, Callable[..., Detector]] = {
            "faces": faces or _default_faces(settings),
            "plates": plates or _default_plates(settings),
            "text": text or _default_text(settings),
        }
        # Detektory (i ich modele) tworzone raz i używane w kolejnych zadaniach.
        self._detectors: dict[tuple[str, Any], Detector] = {}
        self._trackers: dict[TrackCategory, ObjectTracker] = {}

    def _detector(self, kind: str, *args: Any) -> Detector:
        key = (kind, args)
        if key not in self._detectors:
            self._detectors[key] = self._factories[kind](*args)
        return self._detectors[key]

    def begin(self, info: MediaInfo, config: JobConfig) -> None:
        self.info, self.config = info, config
        self.width, self.height = info.width or 0, info.height or 0
        self.frames = 0
        fps = float(info.fps) if info.fps else DEFAULT_FPS
        s = self.settings
        self._embeddings = bool(config.reporters)

        def tracker(
            threshold: float,
            samples: int = 0,
            identity: float | None = None,
            *,
            words: bool = False,
        ) -> ObjectTracker:
            return ObjectTracker(
                fps,
                self.width,
                self.height,
                threshold=threshold,
                stride=s.stride,
                keep_samples=samples,
                same_identity=identity,
                words=words,
            )

        self._trackers = {}
        self._faces = self._plates = self._text = None
        if Category.TWARZE in config.categories:
            if self._embeddings:
                face_tracker = tracker(s.face_threshold, s.reporter_samples, s.face_identity)
            else:
                face_tracker = tracker(s.face_threshold)
            self._trackers[TrackCategory.TWARZ] = face_tracker
            self._faces = self._detector("faces", self._embeddings)
        if Category.TEKST in config.categories:
            self._trackers[TrackCategory.TABLICA] = tracker(s.plate_threshold)
            self._trackers[TrackCategory.TEKST] = tracker(s.text_threshold, words=True)
            self._plates = self._detector("plates")
            self._text = self._detector("text")

    def _stored(self, detections: list[Detection]) -> list[Detection]:
        rotation = self.info.rotation
        return [to_stored(d, rotation, self.width, self.height) for d in detections]

    def _text_words(self, bgr: np.ndarray) -> list[Detection]:
        """Wszystkie słowa z kadru z ``payload`` ``Word`` (tekst i czy to dane osobowe).

        Dane osobowe są szukane w każdym bloku tekstu osobno (``blocks``): numer albo
        nazwisko przeniesione do następnej linii jest wykrywane, a słowa z różnych miejsc
        kadru nie sklejają się w jedno. Słowa bez danych też trafiają do śledzenia: ścieżka
        jest maskowana, jeśli w którejkolwiek klatce słowo je zawierało.
        """
        out = []
        for block in blocks(self._text.detect(bgr)):
            words = [w for line in block for w in line.words]
            if self.config.text_strict_mode:
                flagged = set(range(len(words)))
            else:
                flagged = pii_words([w.payload for w in words], self.config.language)
            out += [replace(w, payload=Word(w.payload, i in flagged)) for i, w in enumerate(words)]
        return out

    def process(self, index: int, rgb: np.ndarray) -> None:
        self.frames = max(self.frames, index + 1)
        if index % self.settings.stride:
            return
        bgr = np.ascontiguousarray(upright(rgb, self.info.rotation)[:, :, ::-1])
        if self._faces is not None:
            faces = self._stored(self._faces.detect(bgr))
            self._trackers[TrackCategory.TWARZ].update(index, faces)
        if self._plates is not None:
            plates = self._stored(self._plates.detect(bgr))
            self._trackers[TrackCategory.TABLICA].update(index, plates)
            words = self._stored(self._text_words(bgr))
            self._trackers[TrackCategory.TEKST].update(index, words)

    def _track(self, category: TrackCategory, obj: TrackedObject) -> Track:
        track = Track(category, obj.boxes, max(obj.scores), source=TrackSource.AUTO)
        if category == TrackCategory.TWARZ and self.config.reporters:
            s = self.settings
            found = match(
                obj.samples,
                self.config.reporters,
                accept=s.reporter_accept,
                review=s.reporter_review,
            )
            track.is_reporter = found.is_reporter
            track.needs_review = found.needs_review
            track.enabled = not found.is_reporter
        return track

    def finish(self) -> list[Track]:
        tracks = [
            self._track(category, obj)
            for category, tracker in self._trackers.items()
            for obj in tracker.finish(self.frames)
            # Tekst bez danych osobowych w żadnej klatce nie jest maskowany (poza trybem ścisłym,
            # w którym oznaczone są wszystkie słowa).
            if category != TrackCategory.TEKST or obj.flagged
        ]
        # Dane zadania (konfiguracja z wektorami profili, teksty z kadrów) nie zostają w pamięci.
        self._trackers = {}
        self.config = None
        clear_cache()
        return tracks
