"""Tablice rejestracyjne (WF-15): YOLOv9 wytrenowany na tablicach (open-image-models)."""

from functools import lru_cache

import numpy as np

from velum_engine.models import plate_path
from velum_engine.vision.geometry import Detection
from velum_engine.vision.settings import VisionSettings, providers


@lru_cache(maxsize=2)
def _detector(settings: VisionSettings):
    from open_image_models import create_detector

    path = plate_path(settings.models_dir)
    if path is None:
        raise RuntimeError(f"Brak modelu tablic w {settings.models_dir}")
    return create_detector(
        path,
        backend="yolo_v9",
        class_labels=["License Plate"],
        conf_thresh=settings.plate_threshold,
        providers=providers(settings.device),
    )


class PlateDetector:
    def __init__(self, settings: VisionSettings) -> None:
        self.settings = settings

    def detect(self, bgr: np.ndarray) -> list[Detection]:
        return [
            Detection(
                float(r.bounding_box.x1),
                float(r.bounding_box.y1),
                float(r.bounding_box.x2),
                float(r.bounding_box.y2),
                float(r.confidence),
            )
            for r in _detector(self.settings).predict(bgr)
        ]
