"""Ustawienia analizy mowy przekazywane przez backend (zmienne VELUM_*)."""

from dataclasses import dataclass
from pathlib import Path

# Częstotliwość próbkowania wejścia modeli mowy (Whisper, sherpa-onnx, ECAPA, WavLM).
SAMPLE_RATE = 16_000


@dataclass(frozen=True)
class AudioSettings:
    models_dir: Path
    device: str = "cpu"
    # Whisper przez faster-whisper (CTranslate2); ``int8`` pozwala na CPU bez GPU.
    whisper_model: str = "large-v3-turbo"
    whisper_compute: str = "int8"
    # Najdłuższy fragment tury mówcy transkrybowany jednym wywołaniem; po każdym fragmencie
    # analiza odnawia znak życia zadania.
    chunk_s: float = 30.0
    # Próg grupowania mówców (FastClusteringConfig w sherpa-onnx).
    diarization_threshold: float = 0.5
    # Rozpoznanie reportera (WF-19): podobieństwo ECAPA od ``voice_accept`` to reporter; udział
    # czasu mowy z widoczną twarzą reportera od ``face_share`` wystarcza przy braku próbki głosu.
    voice_accept: float = 0.50
    face_share: float = 0.80
    # Słowo osoby postronnej o prawdopodobieństwie poniżej progu jest wycinane jako niezrozumiałe.
    asr_unsure: float = 0.30
    # Zmiana głosu: ``knnvc`` (domyślnie) albo ``mcadams`` (lżejsza na CPU).
    voice_method: str = "knnvc"
    # Wycinany przedział słowa jest poszerzany z każdej strony (czasy słów Whispera bywają
    # przesunięte).
    redaction_pad_ms: int = 40
    # Bip zastępujący dane osobowe (WF-20) i przejście na granicach zmienionych przedziałów.
    beep_hz: float = 1000.0
    beep_dbfs: float = -12.0
    crossfade_ms: int = 20
