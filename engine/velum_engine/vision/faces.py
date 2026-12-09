"""Twarze: detekcja SCRFD i wektory cech ArcFace z pakietu ``buffalo_l`` (InsightFace)."""

import io
from functools import lru_cache

import numpy as np
from PIL import Image, ImageOps

from velum_engine.models import face_root
from velum_engine.vision.geometry import Detection
from velum_engine.vision.settings import VisionSettings, providers

ONE_FACE = "Na zdjęciu musi być dokładnie jedna twarz"
# Zdjęcie profilu: większe obrazy odrzucamy, zanim zostaną zdekodowane w całości.
MAX_PHOTO_PIXELS = 50_000_000
# Dozwolone formaty zdjęć profilu; inne dekodery Pillow nie dostają danych z sieci.
PHOTO_FORMATS = ("JPEG", "PNG")
# Zdjęcie profilu to portret z dużą twarzą: standardowe wejście SCRFD. Przy wejściu dla
# klatek (1920) mały portret byłby powiększony tak, że twarz przekroczyłaby zakres detektora.
PHOTO_DET_SIZE = 640
# Wejście zgrubne dla klatek: InsightFace dopasowuje klatkę do wejścia detektora, także ją
# powiększając, więc przy samym 1920 duża twarz (zbliżenie w 1080p, średnia twarz w materiale
# 360p) wychodzi poza największe kotwice SCRFD i ginie. Detekcja idzie na obu rozmiarach,
# a kandydaci są łączeni przez NMS w SCRFD (InsightFace >= 2.1), zanim powstaną wektory cech.
COARSE_DET_SIZE = 640


@lru_cache(maxsize=4)
def _analysis(settings: VisionSettings, embeddings: bool, sizes: tuple[int, ...]):
    from insightface.app import FaceAnalysis

    modules = ["detection", "recognition"] if embeddings else ["detection"]
    device = providers(settings.device)
    app = FaceAnalysis(
        name="buffalo_l",
        root=str(face_root(settings.models_dir)),
        allowed_modules=modules,
        providers=device,
    )
    app.prepare(
        ctx_id=0 if device[0].startswith("CUDA") else -1,
        det_size=[(size, size) for size in sizes],
        det_thresh=settings.face_threshold,
    )
    return app


class FaceDetector:
    """Twarze w obrazie BGR; przy ``embeddings=True`` ``payload`` to wektor ArcFace (512)."""

    def __init__(
        self, settings: VisionSettings, *, embeddings: bool, det_size: int | None = None
    ) -> None:
        self.settings = settings
        self.embeddings = embeddings
        self.det_size = det_size or settings.face_det_size

    @property
    def det_sizes(self) -> tuple[int, ...]:
        """Rozmiary wejścia SCRFD: zadany i zgrubny (gdy zadany jest większy)."""
        return tuple(sorted({min(self.det_size, COARSE_DET_SIZE), self.det_size}))

    def detect(self, bgr: np.ndarray) -> list[Detection]:
        faces = _analysis(self.settings, self.embeddings, self.det_sizes).get(bgr)
        return [
            Detection(
                *(float(v) for v in face.bbox[:4]),
                float(face.det_score),
                np.asarray(face.normed_embedding, np.float32) if self.embeddings else None,
            )
            for face in faces
        ]


def _decode(image: bytes) -> np.ndarray:
    try:
        with Image.open(io.BytesIO(image), formats=PHOTO_FORMATS) as img:
            if img.width * img.height > MAX_PHOTO_PIXELS:
                raise ValueError("Zdjęcie ma za dużą rozdzielczość")
            img = ImageOps.exif_transpose(img).convert("RGB")
            return np.ascontiguousarray(np.asarray(img)[:, :, ::-1])
    except (OSError, Image.DecompressionBombError, SyntaxError):
        raise ValueError("Nie udało się odczytać zdjęcia (dozwolone JPEG i PNG)") from None


def embed_photo(settings: VisionSettings, image: bytes) -> np.ndarray:
    """Wektor cech jedynej twarzy na zdjęciu profilu (WF-42); zdjęcie tylko w pamięci."""
    detector = FaceDetector(settings, embeddings=True, det_size=PHOTO_DET_SIZE)
    faces = detector.detect(_decode(image))
    if len(faces) != 1:
        raise ValueError(ONE_FACE)
    return faces[0].payload
