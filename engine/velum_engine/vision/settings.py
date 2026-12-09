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
    # Bok wejścia detektora twarzy. 1080p bez zmniejszania: twarz 24 px (WF-12) przy wejściu
    # 1280 nie jest wykrywana nawet z progiem 0,3, a przy 1920 ma pewność ok. 0,7. 4K jest
    # zmniejszane o połowę, więc odpowiednik takiej twarzy (48 px) też ma 24 px.
    face_det_size: int = 1920
    face_threshold: float = 0.5
    # Zasada ostrożności: tablica w materiale po kompresji H.264 dostaje od YOLOv9 ok. 0,23,
    # więc próg leży wyraźnie niżej; nadmiarową maskę redaktor wyłączy na podglądzie.
    plate_threshold: float = 0.15
    text_threshold: float = 0.5
    # Rozpoznanie reportera (WF-14, NF-06): od ``accept`` odsłonięty, od ``review`` do
    # sprawdzenia przez redaktora (zamaskowany), poniżej osoba postronna.
    reporter_accept: float = 0.45
    reporter_review: float = 0.30
    reporter_samples: int = 10
    # Ścieżka twarzy jest dzielona, gdy nowy wektor ma z ostatnimi wektorami ścieżki
    # podobieństwo poniżej progu (inna osoba pod tym samym numerem ByteTracka). Ta sama osoba
    # przy rozmyciu ruchem ma ok. 0,5, różne osoby na zdjęciu testowym najwyżej 0,21.
    face_identity: float = 0.35
    # Ręczna maska (WF-25): poniżej tego wyniku VitTrack uznaje obiekt za niepewny (zgubiony
    # obiekt ma ok. 0,1, śledzony 0,6–0,9); dłuższy bok klatki podawanej trackerowi.
    manual_min_score: float = 0.3
    manual_max_side: int = 640


def providers(device: str) -> list[str]:
    """Dostawcy onnxruntime: CUDA tylko wtedy, gdy zamówiona i dostępna."""
    if device == "cuda":
        if "CUDAExecutionProvider" in onnxruntime.get_available_providers():
            return ["CUDAExecutionProvider", "CPUExecutionProvider"]
        logger.warning("VELUM_DEVICE=cuda, ale onnxruntime nie oferuje CUDA; analiza na CPU")
    return ["CPUExecutionProvider"]
