"""Analiza mowy (M5): diaryzacja, transkrypcja, rozpoznanie reportera i dane osobowe."""

from collections.abc import Callable
from dataclasses import replace
from typing import BinaryIO

import numpy as np

from velum_engine import pii
from velum_engine.audio.redaction import extend_word_ends, mark_pii
from velum_engine.audio.reporters import reporter_speakers
from velum_engine.audio.settings import SAMPLE_RATE, AudioSettings
from velum_engine.audio.signal import Turn, load_mono, speech_spans, uncovered
from velum_engine.contract import (
    NO_VISUAL,
    JobConfig,
    MediaInfo,
    Progress,
    SpeechSegment,
    VisualContext,
)

# Mowa spoza tur diaryzacji (np. cichy przechodzień) to osobny mówca, nigdy reporter.
BYSTANDER = "nieznany"

# Udział etapów w postępie analizy mowy.
LOAD = (0.0, 0.05)
DIARIZE = (0.05, 0.30)
TRANSCRIBE = (0.30, 0.90)
REDACT = (0.90, 1.0)


def _band(progress: Progress, band: tuple[float, float]) -> Progress:
    """Postęp etapu (0..1) przeliczony na jego przedział w postępie całej analizy."""
    low, high = band
    # ``min`` chroni przed błędem zaokrąglenia, który cofnąłby postęp o ułamek.
    return lambda value: progress(min(high, low + (high - low) * min(max(value, 0.0), 1.0)))


def _clamp(turns: list[Turn], samples: int) -> list[Turn]:
    """Tury przycięte do długości sygnału; puste i leżące za końcem są pomijane."""
    limit = samples * 1000 // SAMPLE_RATE
    clamped = [replace(t, start_ms=max(t.start_ms, 0), end_ms=min(t.end_ms, limit)) for t in turns]
    return [t for t in clamped if t.end_ms > t.start_ms]


def _cover(segments: list[SpeechSegment], turns: list[Turn]) -> list[SpeechSegment]:
    """Dopisuje segment bez słów dla tury, której transkrypcja nie dała żadnego segmentu.

    Render zmienia głos i wycina tylko przedziały segmentów, a ``_bounds`` zna tury reportera
    tylko z segmentów, więc każda tura musi mieć segment (WF-21, zasada ostrożności)."""
    result = list(segments)
    for turn in turns:
        if not any(
            s.speaker == turn.speaker and s.start_ms < turn.end_ms and s.end_ms > turn.start_ms
            for s in segments
        ):
            result.append(SpeechSegment(turn.speaker, False, turn.start_ms, turn.end_ms, []))
    return sorted(result, key=lambda s: (s.start_ms, s.end_ms))


def _default_diarizer(settings: AudioSettings) -> Callable[[], object]:
    def make():
        from velum_engine.audio.diarization import Diarizer

        return Diarizer(settings)

    return make


def _default_transcriber(settings: AudioSettings) -> Callable[[], object]:
    def make():
        from velum_engine.audio.transcription import Transcriber

        return Transcriber(settings)

    return make


def _default_embedder(settings: AudioSettings) -> Callable[[], object]:
    def make():
        from velum_engine.audio.voice import VoiceEmbedder

        return VoiceEmbedder(settings)

    return make


class SpeechAnalyzer:
    """Implementuje ``AudioAnalyzer``. Modele powstają przy pierwszym użyciu i służą kolejnym
    zadaniom; dźwięk, konfiguracja i wektory profili żyją tylko w czasie ``analyze``."""

    def __init__(
        self,
        settings: AudioSettings,
        *,
        diarizer: Callable[[], object] | None = None,
        transcriber: Callable[[], object] | None = None,
        embedder: Callable[[], object] | None = None,
    ) -> None:
        self.settings = settings
        self._factories = {
            "diarizer": diarizer or _default_diarizer(settings),
            "transcriber": transcriber or _default_transcriber(settings),
            "embedder": embedder or _default_embedder(settings),
        }
        self._models: dict[str, object] = {}

    def _model(self, name: str):
        if name not in self._models:
            self._models[name] = self._factories[name]()
        return self._models[name]

    def analyze(
        self,
        source: BinaryIO,
        info: MediaInfo,
        config: JobConfig,
        progress: Progress,
        visual: VisualContext = NO_VISUAL,
    ) -> list[SpeechSegment]:
        try:
            return self._analyze(source, config, progress, visual)
        finally:
            # Dane zadania nie zostają w pamięci workera (także po wyjątku).
            pii.clear_cache()

    def _analyze(
        self, source: BinaryIO, config: JobConfig, progress: Progress, visual: VisualContext
    ) -> list[SpeechSegment]:
        progress(0.0)
        mono = load_mono(source)
        if mono.size == 0:
            progress(1.0)
            return []
        progress(LOAD[1])

        turns = self._model("diarizer").diarize(mono, _band(progress, DIARIZE))
        turns = _clamp(list(turns), mono.size)
        spans = [(s, e) for s, e in speech_spans(mono, SAMPLE_RATE) if e > s]
        extra = [Turn(BYSTANDER, s, e) for s, e in uncovered(spans, turns)]
        everyone = _clamp(sorted(turns + extra, key=lambda t: t.start_ms), mono.size)
        if not everyone:
            progress(1.0)
            return []

        segments = self._model("transcriber").transcribe(
            mono, everyone, config.language, _band(progress, TRANSCRIBE)
        )
        segments = _cover(list(segments), everyone)
        reporters = self._reporters(mono, turns, config, visual)
        for segment in segments:
            segment.is_reporter = segment.speaker in reporters
        progress(REDACT[0])
        mark_pii(segments, self.settings)
        extend_word_ends(segments, mono, self.settings)
        progress(REDACT[1])
        return segments

    def _reporters(
        self, mono: np.ndarray, turns: list[Turn], config: JobConfig, visual: VisualContext
    ) -> set[str]:
        """Mówcy rozpoznani jako reporter; bez profili nie liczy wektorów głosu."""
        if not config.reporters:
            return set()
        embedder = self._model("embedder")
        voices: dict[str, np.ndarray | None] = {}
        for speaker in sorted({t.speaker for t in turns}):
            spans = [(t.start_ms, t.end_ms) for t in turns if t.speaker == speaker]
            voices[speaker] = embedder.embed(mono, spans)
        return reporter_speakers(turns, voices, config.reporters, visual, self.settings)
