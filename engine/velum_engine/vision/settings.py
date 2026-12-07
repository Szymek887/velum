"""Ustawienia analizy obrazu przekazywane przez backend (zmienne VELUM_*)."""

import logging
from dataclasses import dataclass
from pathlib import Path

import onnxruntime

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class VisionSettings:
    models_dir: Path
    device: str = "cpu"
    # Analizowana co ``stride``-ta klatka; 1 = każda (WF-12). Większa wartość to kompromis
    # na CPU: luki wypełnia śledzenie.
    stride: int = 1
    # Bok wejścia detektora twarzy: twarz 24 px w 1080p ma po skalowaniu ok. 16 px (WF-12).
    face_det_size: int = 1280
    face_threshold: float = 0.5
    plate_threshold: float = 0.25
    text_threshold: float = 0.5
    # Rozpoznanie reportera (WF-14, NF-06): od ``accept`` odsłonięty, od ``review`` do
    # sprawdzenia przez redaktora (zamaskowany), poniżej osoba postronna.
    reporter_accept: float = 0.45
    reporter_review: float = 0.30
    reporter_samples: int = 10


def providers(device: str) -> list[str]:
    """Dostawcy onnxruntime: CUDA tylko wtedy, gdy zamówiona i dostępna."""
    if device == "cuda":
        if "CUDAExecutionProvider" in onnxruntime.get_available_providers():
            return ["CUDAExecutionProvider", "CPUExecutionProvider"]
        logger.warning("VELUM_DEVICE=cuda, ale onnxruntime nie oferuje CUDA; analiza na CPU")
    return ["CPUExecutionProvider"]
