"""Podział nagrania na mówców (sherpa-onnx: segmentacja pyannote + osadzenia WeSpeaker)."""

import os

import numpy as np
import sherpa_onnx

from velum_engine.audio.settings import SAMPLE_RATE, AudioSettings
from velum_engine.audio.signal import Turn
from velum_engine.contract import Progress
from velum_engine.models import segmentation_path, speaker_embedding_path


class Diarizer:
    def __init__(self, settings: AudioSettings) -> None:
        config = sherpa_onnx.OfflineSpeakerDiarizationConfig(
            segmentation=sherpa_onnx.OfflineSpeakerSegmentationModelConfig(
                pyannote=sherpa_onnx.OfflineSpeakerSegmentationPyannoteModelConfig(
                    model=str(segmentation_path(settings.models_dir))
                ),
            ),
            embedding=sherpa_onnx.SpeakerEmbeddingExtractorConfig(
                model=str(speaker_embedding_path(settings.models_dir)),
                num_threads=_threads(),
                provider="cpu",
            ),
            clustering=sherpa_onnx.FastClusteringConfig(
                num_clusters=-1, threshold=settings.diarization_threshold
            ),
            min_duration_on=0.3,
            min_duration_off=0.5,
        )
        if not config.validate():
            raise RuntimeError("nieprawidłowa konfiguracja diaryzacji (sprawdź modele mowy)")
        self._sd = sherpa_onnx.OfflineSpeakerDiarization(config)

    def diarize(self, mono: np.ndarray, progress: Progress) -> list[Turn]:
        """Tury po czasie; etykiety ``S1``, ``S2``, ... wg pierwszej wypowiedzi."""
        if self._sd.sample_rate != SAMPLE_RATE:
            raise RuntimeError(f"model diaryzacji wymaga {self._sd.sample_rate} Hz")
        progress(0.0)

        def callback(processed: int, total: int) -> int:
            progress(processed / total if total else 0.0)
            return 0

        result = self._sd.process(np.ascontiguousarray(mono, np.float32), callback=callback)
        labels: dict[int, str] = {}
        turns: list[Turn] = []
        for segment in result.sort_by_start_time():
            label = labels.setdefault(segment.speaker, f"S{len(labels) + 1}")
            turns.append(Turn(label, round(segment.start * 1000), round(segment.end * 1000)))
        progress(1.0)
        return turns


def _threads() -> int:
    # AudioSettings nie ma liczby wątków; sherpa-onnx nie zyskuje wiele powyżej 4.
    return max(1, min(4, os.cpu_count() or 1))
