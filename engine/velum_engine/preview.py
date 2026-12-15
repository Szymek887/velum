"""Podglądy do widoku przeglądu (WF-24): oryginał i wynik z maskami.

Oryginał bywa w H.265 albo MOV, których nie odtwarza Firefox (NF-18), a 4K jest za ciężkie
do przeglądania w sieci. Podgląd to MP4 z obrazem H.264 (dłuższy bok do 1280 px) i dźwiękiem
AAC; dla MP3 sam dźwięk (M4A). Oba podglądy powstają w jednym przebiegu dekodowania.

Numer klatki podglądu jest taki sam jak w oryginale (kolejność dekodowania), a czasy klatek
są przesunięte tak, żeby pierwsza klatka miała czas 0. ``render_previews`` zwraca czasy
wszystkich klatek w ms, więc interfejs zamienia czas odtwarzacza na numer klatki także przy
zmiennej liczbie klatek na sekundę.

Muxer pisze sekwencyjnie i wraca tylko do nagłówka atomu ``mdat`` na początku pliku (atom
``moov`` na końcu), więc wynik można zapisywać prosto do zaszyfrowanego pliku sejfu.
"""

import math
from collections import defaultdict
from collections.abc import Callable, Iterator
from fractions import Fraction
from typing import BinaryIO, Protocol

import av
import numpy as np

from velum_engine import masks
from velum_engine.audio import render as audio_render
from velum_engine.audio.conversion import VoiceConverter
from velum_engine.audio.settings import AudioSettings
from velum_engine.contract import (
    Box,
    Category,
    JobConfig,
    MaskStyle,
    MediaInfo,
    Progress,
    SpeechSegment,
    Track,
    VideoCodec,
)

MAX_SIDE = 1280
AUDIO_BITRATE = 128_000
VIDEO_OPTIONS = {"preset": "veryfast", "crf": "26"}
# Klatka kluczowa co 2 s: szybkie przewijanie w odtwarzaczu.
KEYFRAME_S = 2


class AudioRedactor(Protocol):
    """Dźwięk podglądu wyniku; ``processed`` mówi interfejsowi, czy słychać w nim zmiany
    dźwięku z renderu (wycięte słowa, zmiana głosu)."""

    processed: bool

    def frames(
        self,
        source: BinaryIO,
        info: MediaInfo,
        segments: list[SpeechSegment],
        config: JobConfig | None,
    ) -> Iterator[av.AudioFrame]: ...


class PassthroughAudioRedactor:
    """Dźwięk oryginału bez zmian."""

    processed = False

    def frames(
        self,
        source: BinaryIO,
        info: MediaInfo,
        segments: list[SpeechSegment],
        config: JobConfig | None,
    ) -> Iterator[av.AudioFrame]:
        source.seek(0)
        with av.open(source) as container:
            if not container.streams.audio:
                return
            yield from container.decode(container.streams.audio[0])


# Długość ramki oddawanej koderowi podglądu (próbki); koder i tak dzieli dźwięk po swojemu.
FRAME_SAMPLES = 1024


class SpeechAudioRedactor:
    """Dźwięk podglądu wyniku taki jak w renderze (WF-20, WF-21, WF-24): bip albo cisza na
    wyciętych słowach i zmiana głosu osób postronnych według bieżącej transkrypcji, z tymi
    samymi ustawieniami i tym samym konwerterem głosu co ``pipeline.render``.

    Gdy zadanie nie obejmuje kategorii Głos albo nie ma czego zmienić, dźwięk zostaje bez
    zmian, jak w wyniku. Model zmiany głosu ładuje się dopiero, gdy są osoby postronne."""

    processed = True

    def __init__(self, settings: AudioSettings, voice: Callable[[], VoiceConverter]) -> None:
        self._settings = settings
        self._voice = voice

    def frames(
        self,
        source: BinaryIO,
        info: MediaInfo,
        segments: list[SpeechSegment],
        config: JobConfig | None,
    ) -> Iterator[av.AudioFrame]:
        speech = config is not None and Category.GLOS in config.categories
        if not speech or not segments:
            yield from PassthroughAudioRedactor().frames(source, info, segments, config)
            return
        edit = audio_render.plan_edit(segments, config.audio_redaction, self._settings)
        if not edit.redacted and not edit.converted:
            yield from PassthroughAudioRedactor().frames(source, info, segments, config)
            return
        audio = audio_render.decode_audio(source)
        if audio is None:
            return
        converter = self._voice() if edit.converted else None
        samples = audio_render.apply(audio.samples, audio.rate, edit, converter, self._settings)
        time_base = Fraction(1, audio.rate)
        for offset in range(0, samples.shape[1], FRAME_SAMPLES):
            chunk = np.ascontiguousarray(samples[:, offset : offset + FRAME_SAMPLES])
            frame = av.AudioFrame.from_ndarray(chunk, format="fltp", layout=audio.layout)
            frame.sample_rate, frame.time_base = audio.rate, time_base
            frame.pts = audio.lead + offset
            yield frame


def preview_size(width: int, height: int) -> tuple[int, int]:
    """Wymiary podglądu: dłuższy bok najwyżej ``MAX_SIDE``, oba parzyste."""
    scale = min(1.0, MAX_SIDE / max(width, height))
    return (
        max(2, math.floor(width * scale / 2) * 2),
        max(2, math.floor(height * scale / 2) * 2),
    )


def _video_stream(container: av.container.InputContainer):
    for stream in container.streams.video:
        if not stream.disposition & av.stream.Disposition.attached_pic:
            return stream
    return None


def _encode_audio(frames: Iterator[av.AudioFrame], offset_s: float) -> tuple[list, object]:
    """Koduje dźwięk do AAC w pamięci (ok. 1 MB na minutę), żeby przeplatać go z obrazem."""
    encoder = av.AudioCodecContext.create("aac", "w")
    resampler = None
    packets: list[av.Packet] = []
    opened = False
    for frame in frames:
        if not opened:
            encoder.sample_rate = frame.sample_rate
            encoder.layout = "stereo" if frame.layout.nb_channels > 1 else "mono"
            encoder.format = "fltp"
            encoder.bit_rate = AUDIO_BITRATE
            encoder.time_base = Fraction(1, frame.sample_rate)
            encoder.open()
            resampler = av.AudioResampler(
                format="fltp", layout=encoder.layout, rate=frame.sample_rate
            )
            opened = True
        shift = round(offset_s * frame.sample_rate)
        for out in resampler.resample(frame):
            if out.pts is not None:
                out.pts = max(0, out.pts - shift)
            packets.extend(encoder.encode(out))
    if not opened:
        return [], None
    for out in resampler.resample(None):
        packets.extend(encoder.encode(out))
    packets.extend(encoder.encode(None))
    return packets, encoder


class _Output:
    """Jeden plik podglądu: obraz H.264 i przeplatany z nim dźwięk AAC."""

    def __init__(self, dst: BinaryIO, info: MediaInfo, audio: tuple[list, object] | None, rate):
        self.container = av.open(dst, "w", format="mp4")
        self.video = None
        if info.video_codec != VideoCodec.BRAK:
            width, height = preview_size(info.width, info.height)
            self.video = self.container.add_stream("libx264", rate=rate, options=VIDEO_OPTIONS)
            self.video.width, self.video.height, self.video.pix_fmt = width, height, "yuv420p"
            self.video.codec_context.gop_size = max(1, round(float(rate or 25) * KEYFRAME_S))
            if info.rotation:
                self.video.set_display_rotation(info.rotation)
        self.audio = None
        self.pending: list = []
        if audio is not None and audio[0]:
            packets, encoder = audio
            self.audio = self.container.add_stream("aac", rate=encoder.sample_rate)
            self.audio.layout = encoder.layout
            self.audio.time_base = encoder.time_base
            self.pending = list(packets)

    def configure_time_base(self, time_base: Fraction) -> None:
        if self.video is not None:
            self.video.time_base = time_base
            self.video.codec_context.time_base = time_base

    def mux_audio_until(self, seconds: float | None) -> None:
        while self.pending and (
            seconds is None or self.pending[0].pts * self.pending[0].time_base <= seconds
        ):
            packet = self.pending.pop(0)
            packet.stream = self.audio
            self.container.mux(packet)

    def add(self, frame: av.VideoFrame, seconds: float) -> None:
        self.mux_audio_until(seconds)
        self.container.mux(self.video.encode(frame))

    def close(self) -> None:
        if self.video is not None:
            self.container.mux(self.video.encode())
        self.mux_audio_until(None)
        self.container.close()


def _boxes_by_frame(tracks: list[Track]) -> dict[int, list[Box]]:
    by_frame: dict[int, list[Box]] = defaultdict(list)
    for track in tracks:
        if track.enabled:
            for box in track.boxes:
                by_frame[box.frame].append(box)
    return by_frame


def _scaled(box: Box, sx: float, sy: float) -> Box:
    x0, y0 = math.floor(box.x * sx), math.floor(box.y * sy)
    x1, y1 = math.ceil((box.x + box.w) * sx), math.ceil((box.y + box.h) * sy)
    return Box(box.frame, x0, y0, max(1, x1 - x0), max(1, y1 - y0))


def _masked(frame: av.VideoFrame, boxes: list[Box], style: MaskStyle, sx: float, sy: float):
    """Maski w rozdzielczości podglądu: ramka powiększona jak w renderze (WF-17)."""
    data = frame.to_ndarray(format="yuv420p")
    h, w = frame.height, frame.width
    quarter = (h // 2) * (w // 2)
    flat = data.reshape(-1)
    planes = (
        flat[: h * w].reshape(h, w),
        flat[h * w : h * w + quarter].reshape(h // 2, w // 2),
        flat[h * w + quarter : h * w + 2 * quarter].reshape(h // 2, w // 2),
    )
    for box in boxes:
        scaled = _scaled(box, sx, sy)
        rect = masks.expand(scaled, w, h)
        if rect is not None:
            masks.apply(planes, rect, style, scaled.h, 8)
    return av.VideoFrame.from_ndarray(np.ascontiguousarray(data), format="yuv420p")


def render_previews(
    source: BinaryIO,
    info: MediaInfo,
    tracks: list[Track],
    *,
    original: BinaryIO | None,
    result: BinaryIO | None,
    redactor: AudioRedactor,
    segments: list[SpeechSegment] | None = None,
    config: JobConfig | None = None,
    style: MaskStyle = MaskStyle.WYPELNIENIE,
    progress: Progress | None = None,
) -> list[int]:
    """Zapisuje podgląd oryginału i (albo) wyniku; zwraca czasy klatek w ms od pierwszej."""
    report = progress or (lambda _value: None)
    source.seek(0)
    offset_s = 0.0
    rate = None
    time_base = None
    with av.open(source) as probe_container:
        stream = _video_stream(probe_container) if info.video_codec != VideoCodec.BRAK else None
        if stream is not None:
            rate = stream.average_rate or stream.guessed_rate
            time_base = stream.time_base
            first = next(probe_container.decode(stream), None)
            if first is not None and first.pts is not None:
                offset_s = float(first.pts * first.time_base)

    audio_original = (
        _encode_audio(PassthroughAudioRedactor().frames(source, info, [], config), offset_s)
        if original is not None
        else None
    )
    audio_result = None
    if result is not None:
        audio_result = _encode_audio(
            redactor.frames(source, info, segments or [], config), offset_s
        )
    outputs: list[tuple[_Output, bool]] = []
    try:
        if original is not None:
            outputs.append((_Output(original, info, audio_original, rate), False))
        if result is not None:
            outputs.append((_Output(result, info, audio_result, rate), True))
        times: list[int] = []
        if stream is not None:
            for output, _ in outputs:
                output.configure_time_base(time_base)
            times = _video_pass(source, info, tracks, outputs, style, report)
        for output, _ in outputs:
            output.close()
    finally:
        source.seek(0)
    report(1.0)
    return times


def _video_pass(source, info, tracks, outputs, style, report) -> list[int]:
    width, height = preview_size(info.width, info.height)
    sx, sy = width / info.width, height / info.height
    by_frame = _boxes_by_frame(tracks)
    total = info.frame_count or 0
    times: list[int] = []
    shift = None
    source.seek(0)
    with av.open(source) as container:
        stream = _video_stream(container)
        for index, frame in enumerate(container.decode(stream)):
            if shift is None:
                shift = frame.pts or 0
            pts = (frame.pts or 0) - shift
            seconds = float(pts * frame.time_base)
            times.append(round(seconds * 1000))
            scaled = frame.reformat(width=width, height=height, format="yuv420p")
            for output, masked in outputs:
                boxes = by_frame.get(index) if masked else None
                out = _masked(scaled, boxes, style, sx, sy) if boxes else scaled
                if out is scaled:
                    out = scaled.reformat()
                out.pts, out.time_base = pts, frame.time_base
                out.pict_type = av.video.frame.PictureType.NONE
                output.add(out, seconds)
            if total:
                report(min((index + 1) / total, 0.99))
    return times
