"""Pobieranie wytrenowanych modeli do katalogu ``VELUM_MODELS_DIR``.

Serwer działa on-premise bez dostępu do internetu, więc modele trafiają do obrazu przy jego
budowie: ``python -m velum_engine.models fetch <katalog> [--whisper NAZWA]``. Modele OCR są
w pakiecie ``rapidocr``, a modele spaCy instalowane jako pakiety Pythona.

Modele mowy (M5): Whisper (faster-whisper), segmentacja i wektory mówców sherpa-onnx, ECAPA
SpeechBrain oraz kNN-VC (WavLM-Large, HiFi-GAN) z cechami puli głosów docelowych.
"""

import argparse
import contextlib
import hashlib
import io
import tarfile
import urllib.request
from collections.abc import Iterator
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

DEFAULT_WHISPER = "large-v3-turbo"

# Wydania sherpa-onnx na GitHubie (pisownia „recongition” jest taka, jak w nazwie wydania).
_SHERPA = "https://github.com/k2-fsa/sherpa-onnx/releases/download"
SEGMENTATION_URL = (
    f"{_SHERPA}/speaker-segmentation-models/sherpa-onnx-pyannote-segmentation-3-0.tar.bz2"
)
SEGMENTATION_MEMBER = "sherpa-onnx-pyannote-segmentation-3-0/model.onnx"
EMBEDDING_FILE = "wespeaker_en_voxceleb_resnet34_LM.onnx"
EMBEDDING_URL = f"{_SHERPA}/speaker-recongition-models/{EMBEDDING_FILE}"

ECAPA_REPO = "speechbrain/spkrec-ecapa-voxceleb"
ECAPA_FILES = ("hyperparams.yaml", "embedding_model.ckpt", "mean_var_norm_emb.ckpt")

KNNVC_REPO = "bshall/knn-vc"
# Pliki, które ``torch.hub`` zostawia w ``TORCH_HOME`` po wczytaniu kNN-VC.
KNNVC_FILES = ("hub/checkpoints/WavLM-Large.pt", "hub/checkpoints/prematch_g_02500000.pt")
KNNVC_REPO_DIR = "hub/bshall_knn-vc_master"

# Pula głosów docelowych: mówcy z LibriSpeech test-clean (CC BY 4.0).
LIBRISPEECH_URL = "https://www.openslr.org/resources/12/test-clean.tar.gz"
KNNVC_TARGET_COUNT = 8
KNNVC_TARGET_SECONDS = 300.0
LIBRISPEECH_RATE = 16_000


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


def whisper_dir(models_dir: Path, name: str) -> Path:
    return models_dir / "whisper" / name


def segmentation_path(models_dir: Path) -> Path:
    return models_dir / "sherpa" / "segmentation" / "model.onnx"


def speaker_embedding_path(models_dir: Path) -> Path:
    return models_dir / "sherpa" / EMBEDDING_FILE


def ecapa_dir(models_dir: Path) -> Path:
    return models_dir / "speechbrain" / "ecapa"


def torch_home(models_dir: Path) -> Path:
    return models_dir / "torch"


def knnvc_targets(models_dir: Path) -> list[Path]:
    """Cechy WavLM głosów docelowych (jeden plik ``.pt`` na mówcę), posortowane po nazwie."""
    return sorted((models_dir / "knnvc" / "targets").glob("*.pt"))


@contextlib.contextmanager
def torch_hub_dir(models_dir: Path) -> Iterator[Path]:
    """Na czas bloku ``torch.hub`` trzyma pliki w ``<models_dir>/torch/hub``; po bloku przywraca
    poprzedni katalog, więc reszta procesu nie widzi zmiany."""
    import torch

    home = torch_home(models_dir)
    previous = getattr(torch.hub, "_hub_dir", None)
    torch.hub.set_dir(str(home / "hub"))
    try:
        yield home
    finally:
        torch.hub._hub_dir = previous


def _knnvc_hub_ready(models_dir: Path) -> bool:
    home = torch_home(models_dir)
    return (home / KNNVC_REPO_DIR).is_dir() and all((home / f).is_file() for f in KNNVC_FILES)


def missing_vision(models_dir: Path) -> list[str]:
    """Brakujące pliki modeli obrazu (pusta lista: wszystko na miejscu)."""
    absent = [
        f"{FACE_PACK}/{name}" for name in FACE_FILES if not (_face_dir(models_dir) / name).is_file()
    ]
    if plate_path(models_dir) is None:
        absent.append(PLATE_MODEL)
    if not tracker_path(models_dir).is_file():
        absent.append(TRACKER_FILE)
    return absent


def missing_speech(models_dir: Path, *, whisper: str = DEFAULT_WHISPER) -> list[str]:
    """Brakujące modele mowy (nazwy: ``whisper/<model>``, ``sherpa/...``, ``ecapa``, ``knnvc``)."""
    absent = []
    if not (whisper_dir(models_dir, whisper) / "model.bin").is_file():
        absent.append(f"whisper/{whisper}")
    if not segmentation_path(models_dir).is_file():
        absent.append("sherpa/segmentation")
    if not speaker_embedding_path(models_dir).is_file():
        absent.append("sherpa/embedding")
    if any(not (ecapa_dir(models_dir) / name).is_file() for name in ECAPA_FILES):
        absent.append("ecapa")
    if not _knnvc_hub_ready(models_dir) or len(knnvc_targets(models_dir)) < KNNVC_TARGET_COUNT:
        absent.append("knnvc")
    return absent


def missing(models_dir: Path, *, whisper: str = DEFAULT_WHISPER) -> list[str]:
    """Brakujące pliki modeli obrazu i mowy (pusta lista: wszystko na miejscu)."""
    return missing_vision(models_dir) + missing_speech(models_dir, whisper=whisper)


def _download(url: str) -> bytes:
    with urllib.request.urlopen(url, timeout=120) as response:  # noqa: S310 (stałe adresy https)
        return response.read()


def _write_atomic(path: Path, data: bytes) -> None:
    """Zapis przez plik tymczasowy: przerwane pobieranie nie zostawia połowy modelu."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".part")
    tmp.write_bytes(data)
    tmp.replace(path)


def _fetch_sherpa(models_dir: Path) -> None:
    if not segmentation_path(models_dir).is_file():
        with tarfile.open(fileobj=io.BytesIO(_download(SEGMENTATION_URL)), mode="r:bz2") as tar:
            member = tar.extractfile(SEGMENTATION_MEMBER)
            if member is None:
                raise RuntimeError(f"W archiwum brak pliku {SEGMENTATION_MEMBER}")
            _write_atomic(segmentation_path(models_dir), member.read())
    if not speaker_embedding_path(models_dir).is_file():
        _write_atomic(speaker_embedding_path(models_dir), _download(EMBEDDING_URL))


def _fetch_ecapa(models_dir: Path) -> None:
    if all((ecapa_dir(models_dir) / name).is_file() for name in ECAPA_FILES):
        return
    from huggingface_hub import snapshot_download

    snapshot_download(ECAPA_REPO, local_dir=ecapa_dir(models_dir), allow_patterns=list(ECAPA_FILES))


def _decode_flac(data: bytes):
    """Dekoduje nagranie do mono float32 16 kHz (tylko w pamięci)."""
    import av
    import numpy as np

    with av.open(io.BytesIO(data)) as container:
        resampler = av.AudioResampler(format="fltp", layout="mono", rate=LIBRISPEECH_RATE)
        parts = []
        for frame in container.decode(audio=0):
            for out in resampler.resample(frame):
                parts.append(out.to_ndarray()[0])
        for out in resampler.resample(None):
            parts.append(out.to_ndarray()[0])
    return np.concatenate(parts).astype(np.float32) if parts else np.zeros(0, np.float32)


def librispeech_speakers(stream, count: int, seconds: float) -> dict[str, list]:
    """Czyta strumień ``tar.gz`` LibriSpeech i zbiera ``count`` pierwszych mówców.

    Dla każdego mówcy zbiera nagrania (mono 16 kHz) do ``seconds`` sekund mowy. Kończy czytanie,
    gdy wszyscy mówcy mają dość mowy, więc całe archiwum nie jest pobierane. Nic nie trafia na
    dysk.
    """
    speakers: dict[str, list] = {}
    length: dict[str, float] = {}
    with tarfile.open(fileobj=stream, mode="r|gz") as tar:
        for entry in tar:
            if not entry.isfile() or not entry.name.endswith(".flac"):
                continue
            speaker = Path(entry.name).name.split("-")[0]
            if speaker not in speakers:
                if len(speakers) >= count:
                    continue
                speakers[speaker], length[speaker] = [], 0.0
            if length[speaker] >= seconds:
                continue
            handle = tar.extractfile(entry)
            if handle is None:
                continue
            wav = _decode_flac(handle.read())
            speakers[speaker].append(wav)
            length[speaker] += len(wav) / LIBRISPEECH_RATE
            if len(speakers) == count and all(v >= seconds for v in length.values()):
                break
    return speakers


def _fetch_knnvc(models_dir: Path) -> None:
    import torch

    torch_home(models_dir).mkdir(parents=True, exist_ok=True)
    need_targets = len(knnvc_targets(models_dir)) < KNNVC_TARGET_COUNT
    if _knnvc_hub_ready(models_dir) and not need_targets:
        return
    with torch_hub_dir(models_dir):
        knn_vc = torch.hub.load(
            KNNVC_REPO, "knn_vc", pretrained=True, prematched=True, trust_repo=True, device="cpu"
        )
    if not need_targets:
        return
    targets = models_dir / "knnvc" / "targets"
    targets.mkdir(parents=True, exist_ok=True)
    with urllib.request.urlopen(LIBRISPEECH_URL, timeout=120) as response:  # noqa: S310
        speakers = librispeech_speakers(response, KNNVC_TARGET_COUNT, KNNVC_TARGET_SECONDS)
    for speaker, wavs in speakers.items():
        feats = knn_vc.get_matching_set([torch.from_numpy(w) for w in wavs])
        tmp = targets / f"{speaker}.pt.part"
        torch.save(feats.cpu(), tmp)
        tmp.replace(targets / f"{speaker}.pt")


def fetch_vision(models_dir: Path) -> None:
    """Pobiera brakujące modele obrazu; obecnych nie pobiera ponownie."""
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


def fetch_speech(models_dir: Path, *, whisper: str = DEFAULT_WHISPER) -> None:
    """Pobiera brakujące modele mowy; obecnych nie pobiera ponownie."""
    if f"whisper/{whisper}" in missing_speech(models_dir, whisper=whisper):
        from faster_whisper import download_model

        download_model(whisper, output_dir=str(whisper_dir(models_dir, whisper)))
    _fetch_sherpa(models_dir)
    _fetch_ecapa(models_dir)
    _fetch_knnvc(models_dir)


def fetch(models_dir: Path, *, whisper: str = DEFAULT_WHISPER) -> None:
    """Pobiera brakujące modele obrazu i mowy; obecnych nie pobiera ponownie."""
    fetch_vision(models_dir)
    fetch_speech(models_dir, whisper=whisper)


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m velum_engine.models")
    sub = parser.add_subparsers(dest="command", required=True)
    fetch_parser = sub.add_parser("fetch", help="pobierz modele")
    fetch_parser.add_argument("directory", type=Path)
    fetch_parser.add_argument(
        "--whisper", default=DEFAULT_WHISPER, help="model Whisper (domyślnie large-v3-turbo)"
    )
    args = parser.parse_args()
    fetch(args.directory, whisper=args.whisper)
    absent = missing(args.directory, whisper=args.whisper)
    if absent:
        raise SystemExit(f"Nie udało się pobrać: {', '.join(absent)}")
    print(f"Modele gotowe w {args.directory}")


if __name__ == "__main__":
    main()
