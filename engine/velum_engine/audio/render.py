"""Zastępowanie wyciętych słów bipem lub ciszą i zmiana głosu osób postronnych (WF-20, WF-21).

Działa na dźwięku w pamięci (``float32``, kształt ``(kanały, próbki)``); przedziały poza
zmienionymi zostają bit w bit takie jak w wejściu.
"""

from collections.abc import Callable
from dataclasses import dataclass
from fractions import Fraction
from math import gcd
from typing import BinaryIO

import av
import numpy as np
from scipy.signal import resample_poly

from velum_engine.audio.conversion import VoiceConverter
from velum_engine.audio.redaction import redacted_spans
from velum_engine.audio.settings import SAMPLE_RATE, AudioSettings
from velum_engine.contract import AudioCodec, AudioRedaction, SpeechSegment

BEEP_FADE_MS = 5
DEFAULT_BIT_RATE = 192_000
# Enkoder kodeka wejścia (ten sam kodek, więc plik zachowuje format).
ENCODERS = {AudioCodec.AAC: "aac", AudioCodec.MP3: "libmp3lame"}


@dataclass(frozen=True)
class AudioEdit:
    """Zmiany dźwięku w ms: ``redacted`` to przedziały bipa/ciszy, ``converted`` to
    (mówca, początek, koniec) mowy osób postronnych do zmiany głosu."""

    redacted: tuple[tuple[int, int], ...]
    converted: tuple[tuple[str, int, int], ...]
    style: AudioRedaction


def plan_edit(
    segments: list[SpeechSegment], style: AudioRedaction, settings: AudioSettings
) -> AudioEdit:
    """Wycinane słowa oraz mowa osób postronnych (także ``nieznany``). Gdy reporter mówi
    razem z osobą postronną, ten moment należy do osoby postronnej i też jest zmieniany."""
    merged: dict[str, list[list[int]]] = {}
    for segment in sorted(segments, key=lambda s: s.start_ms):
        if segment.is_reporter or segment.end_ms <= segment.start_ms:
            continue
        spans = merged.setdefault(segment.speaker, [])
        if spans and segment.start_ms <= spans[-1][1]:
            spans[-1][1] = max(spans[-1][1], segment.end_ms)
        else:
            spans.append([segment.start_ms, segment.end_ms])
    converted = sorted(
        ((speaker, start, end) for speaker, spans in merged.items() for start, end in spans),
        key=lambda item: (item[1], item[2]),
    )
    return AudioEdit(
        tuple(redacted_spans(segments, settings.redaction_pad_ms)), tuple(converted), style
    )


def _resample(x: np.ndarray, source: int, target: int) -> np.ndarray:
    if source == target:
        return x
    divisor = gcd(source, target)
    return resample_poly(x, target // divisor, source // divisor).astype(np.float32)


def _fit(x: np.ndarray, length: int) -> np.ndarray:
    """Przycina albo dopełnia zerami do ``length`` próbek."""
    if len(x) >= length:
        return x[:length]
    return np.pad(x, (0, length - len(x)))


def _to_samples(ms: int, rate: int, length: int) -> int:
    return min(max(ms * rate // 1000, 0), length)


def _convert_interval(
    out: np.ndarray,
    source: np.ndarray,
    rate: int,
    speaker: str,
    begin: int,
    end: int,
    converter: VoiceConverter,
    fade: int,
) -> None:
    mono = source[:, begin:end].mean(axis=0, dtype=np.float32)
    converted = converter.convert(_resample(mono, rate, SAMPLE_RATE), speaker)
    converted = np.clip(
        _fit(_resample(np.asarray(converted, np.float32), SAMPLE_RATE, rate), end - begin), -1, 1
    )
    weight = np.ones(end - begin, np.float32)
    fade = min(fade, (end - begin) // 2)
    if fade:
        ramp = np.linspace(0.0, 1.0, fade, endpoint=False, dtype=np.float32)
        weight[:fade] = ramp
        weight[-fade:] = ramp[::-1]
    out[:, begin:end] = out[:, begin:end] * (1 - weight) + converted * weight


def _beep(length: int, rate: int, settings: AudioSettings) -> np.ndarray:
    t = np.arange(length) / rate
    beep = (10 ** (settings.beep_dbfs / 20) * np.sin(2 * np.pi * settings.beep_hz * t)).astype(
        np.float32
    )
    fade = min(BEEP_FADE_MS * rate // 1000, length // 2)
    if fade:
        ramp = np.linspace(0.0, 1.0, fade, endpoint=False, dtype=np.float32)
        beep[:fade] *= ramp
        beep[-fade:] *= ramp[::-1]
    return beep


def apply(
    samples: np.ndarray,
    rate: int,
    edit: AudioEdit,
    converter: VoiceConverter | None,
    settings: AudioSettings,
    progress: Callable[[float], None] | None = None,
) -> np.ndarray:
    """Zwraca kopię ``samples``: najpierw zmiana głosu, potem bip albo cisza na wyciętych
    słowach (żeby nic z konwersji nie przebiło spod bipa)."""
    if edit.converted and converter is None:
        # Pominięcie konwersji ujawniłoby głosy osób postronnych.
        raise RuntimeError("Brak konwertera głosu, a w nagraniu są osoby postronne do zmiany głosu")
    out = samples.copy()
    length = samples.shape[1]
    fade = settings.crossfade_ms * rate // 1000
    for done, (speaker, start, stop) in enumerate(edit.converted):
        begin, end = _to_samples(start, rate, length), _to_samples(stop, rate, length)
        if end > begin:
            assert converter is not None
            _convert_interval(out, samples, rate, speaker, begin, end, converter, fade)
        if progress:
            progress((done + 1) / len(edit.converted))
    for start, stop in edit.redacted:
        begin, end = _to_samples(start, rate, length), _to_samples(stop, rate, length)
        if end <= begin:
            continue
        if edit.style == AudioRedaction.BIP:
            out[:, begin:end] = _beep(end - begin, rate, settings)
        else:
            out[:, begin:end] = 0.0
    return out


@dataclass(frozen=True)
class DecodedAudio:
    """Cała pierwsza ścieżka dźwiękowa w pamięci wraz z parametrami do ponownego kodowania."""

    samples: np.ndarray  # (kanały, n), float32
    rate: int
    layout: str
    bit_rate: int
    # Przesunięcie pierwszej próbki względem początku osi czasu (w próbkach), by nie
    # rozjechać dźwięku z obrazem, gdy wejście zaczyna dźwięk po zerze.
    lead: int


def decode_audio(source: BinaryIO) -> DecodedAudio | None:
    """Dekoduje pierwszą ścieżkę dźwiękową do ``float32`` o parametrach wejścia."""
    source.seek(0)
    with av.open(source) as container:
        if not container.streams.audio:
            return None
        stream = container.streams.audio[0]
        context = stream.codec_context
        layout = context.layout.name
        resampler = av.AudioResampler(format="fltp", layout=layout, rate=context.sample_rate)
        chunks: list[np.ndarray] = []
        lead: int | None = None
        for frame in container.decode(stream):
            if lead is None and frame.pts is not None and frame.time_base is not None:
                lead = max(0, round(frame.pts * frame.time_base * context.sample_rate))
            chunks.extend(f.to_ndarray() for f in resampler.resample(frame))
        chunks.extend(f.to_ndarray() for f in resampler.resample(None))
        channels = len(context.layout.channels)
        samples = (
            np.concatenate(chunks, axis=1).astype(np.float32)
            if chunks
            else np.zeros((channels, 0), np.float32)
        )
        bit_rate = stream.bit_rate or context.bit_rate or DEFAULT_BIT_RATE
        return DecodedAudio(samples, context.sample_rate, layout, bit_rate, lead or 0)


def add_encoder(out, codec: AudioCodec, audio: DecodedAudio):
    """Strumień wyjściowy z enkoderem kodeka wejścia i jego częstotliwością, układem i bitrate."""
    stream = out.add_stream(ENCODERS[codec], rate=audio.rate)
    stream.layout = audio.layout
    stream.bit_rate = audio.bit_rate
    return stream


def encode_audio(
    out,
    stream,
    samples: np.ndarray,
    lead: int,
    progress: Callable[[float], None] | None = None,
) -> None:
    """Koduje ``samples`` ramkami o długości ``frame_size`` enkodera, z czasem w próbkach
    (pierwsza próbka w chwili ``lead``), i opróżnia enkoder."""
    context = stream.codec_context
    size = context.frame_size or 1024
    total = samples.shape[1]
    for offset in range(0, total, size):
        chunk = np.ascontiguousarray(samples[:, offset : offset + size])
        frame = av.AudioFrame.from_ndarray(chunk, format="fltp", layout=context.layout.name)
        frame.sample_rate, frame.pts = context.sample_rate, lead + offset
        frame.time_base = Fraction(1, context.sample_rate)
        out.mux(stream.encode(frame))
        if progress and (offset // size) % 64 == 0:
            progress(offset / total)
    out.mux(stream.encode())
