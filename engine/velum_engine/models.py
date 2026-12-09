"""Pobieranie wytrenowanych modeli do katalogu ``VELUM_MODELS_DIR``.

Serwer działa on-premise bez dostępu do internetu, więc modele trafiają do obrazu przy jego
budowie: ``python -m velum_engine.models fetch <katalog>``. Modele OCR są w pakiecie
``rapidocr``, a modele spaCy instalowane jako pakiety Pythona.
"""

import argparse
import hashlib
import urllib.request
from pathlib import Path

FACE_PACK = "buffalo_l"
FACE_FILES = ("det_10g.onnx", "w600k_r50.onnx")
PLATE_MODEL = "yolo-v9-s-608-license-plate-end2end"
# Tracker ręcznych masek (WF-25): VitTrack z OpenCV Zoo, Apache-2.0.
TRACKER_FILE = "object_tracking_vittrack_2023sep.onnx"
TRACKER_URL = (
    "https://github.com/opencv/opencv_zoo/raw/main/models/object_tracking_vittrack/" + TRACKER_FILE
)
TRACKER_SHA256 = "2990f0b7cd44d92afa48cd97db6de7be113fc1d9594fddb74e2725c10478e91d"


def face_root(models_dir: Path) -> Path:
    return models_dir / "insightface"


def plate_dir(models_dir: Path) -> Path:
    return models_dir / "open-image-models"


def _face_dir(models_dir: Path) -> Path:
    return face_root(models_dir) / "models" / FACE_PACK


def plate_path(models_dir: Path) -> Path | None:
    found = sorted(plate_dir(models_dir).glob("yolo-v9-s-608-license-plate*.onnx"))
    return found[0] if found else None


def tracker_path(models_dir: Path) -> Path:
    return models_dir / "opencv" / TRACKER_FILE


def _fetch_tracker(models_dir: Path) -> None:
    dst = tracker_path(models_dir)
    dst.parent.mkdir(parents=True, exist_ok=True)
    with urllib.request.urlopen(TRACKER_URL, timeout=60) as response:  # noqa: S310 (stały adres)
        data = response.read()
    if hashlib.sha256(data).hexdigest() != TRACKER_SHA256:
        raise RuntimeError(f"Niezgodna suma kontrolna modelu {TRACKER_FILE}")
    part = dst.with_suffix(".part")
    part.write_bytes(data)
    part.replace(dst)


def missing(models_dir: Path) -> list[str]:
    """Brakujące pliki modeli (pusta lista: wszystko na miejscu)."""
    absent = [
        f"{FACE_PACK}/{name}" for name in FACE_FILES if not (_face_dir(models_dir) / name).is_file()
    ]
    if plate_path(models_dir) is None:
        absent.append(PLATE_MODEL)
    if not tracker_path(models_dir).is_file():
        absent.append(TRACKER_FILE)
    return absent


def fetch(models_dir: Path) -> None:
    """Pobiera brakujące modele; obecnych nie pobiera ponownie."""
    if any(not (_face_dir(models_dir) / name).is_file() for name in FACE_FILES):
        from insightface.utils.storage import download

        download("models", FACE_PACK, force=True, root=str(face_root(models_dir)))
        (face_root(models_dir) / "models" / f"{FACE_PACK}.zip").unlink(missing_ok=True)
    if plate_path(models_dir) is None:
        from open_image_models.detection.core.hub import download_model

        plate_dir(models_dir).mkdir(parents=True, exist_ok=True)
        download_model(PLATE_MODEL, save_directory=plate_dir(models_dir))
    if not tracker_path(models_dir).is_file():
        _fetch_tracker(models_dir)


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m velum_engine.models")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("fetch", help="pobierz modele").add_argument("directory", type=Path)
    args = parser.parse_args()
    fetch(args.directory)
    absent = missing(args.directory)
    if absent:
        raise SystemExit(f"Nie udało się pobrać: {', '.join(absent)}")
    print(f"Modele gotowe w {args.directory}")


if __name__ == "__main__":
    main()
