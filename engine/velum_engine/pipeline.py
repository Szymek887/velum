"""Pipeline silnika: analiza materiału i render wyniku z maskami (WF-08, WF-17, WF-26).

Źródłem jest obiekt plikowy z ``seek`` (czytnik sejfu), więc jawna treść nie trafia na
dysk. Render zachowuje kontener, kodeki, rozdzielczość, znaczniki czasu i liczbę klatek;
dźwięk jest kopiowany pakietami bez ponownego kodowania. Wynik nie zawiera metadanych
globalnych, okładek, napisów ani strumieni danych, bo mogą zdradzać tożsamość lub miejsce.
"""

import os
from collections import defaultdict, deque
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import BinaryIO

import av

from velum_engine import masks
from velum_engine.analyzers import AudioAnalyzer, VideoAnalyzer
from velum_engine.audio import render as audio_render
from velum_engine.audio.conversion import VoiceConverter
from velum_engine.audio.settings import AudioSettings
from velum_engine.contract import (
    AnalysisResult,
    AudioCodec,
    AudioRedaction,
    Box,
    Category,
    Container,
    JobConfig,
    MaskStyle,
    MediaInfo,
    Progress,
    SpeechSegment,
    Track,
    VideoCodec,
    VisualContext,
)

VIDEO_CATEGORIES = frozenset({Category.TWARZE, Category.TEKST})
_MUXERS = {Container.MP4: "mp4", Container.MOV: "mov", Container.MP3: "mp3"}
_ENCODERS = {
    VideoCodec.H264: ("libx264", {"crf": "18"}),
    VideoCodec.H265: ("libx265", {"crf": "20", "x265-params": "log-level=error"}),
}


def _video_stream(container: av.container.InputContainer) -> av.video.stream.VideoStream | None:
    for stream in container.streams.video:
        if not stream.disposition & av.stream.Disposition.attached_pic:
            return stream
    return None


def _reporter(info: MediaInfo, progress: Progress):
    total = info.frame_count or 0

    def report(done: int) -> None:
        if total:
            progress(min(done / total, 0.99))

    return report


class _Phases:
    """Dzieli postęp całej analizy na równe części dla kolejnych etapów (obraz, mowa).

    Każdy etap raportuje od 0 do 1 we własnej skali; łączny postęp nigdy nie maleje
    i nie osiąga 1 przed końcem całej analizy.
    """

    def __init__(self, progress: Progress, count: int) -> None:
        self._progress = progress
        self._count = max(count, 1)
        self._index = 0
        self._last = 0.0

    def next(self) -> Progress:
        start, share = self._index / self._count, 1 / self._count
        self._index += 1

        def report(value: float) -> None:
            overall = min(start + share * min(max(value, 0.0), 1.0), 0.99)
            if overall > self._last:
                self._last = overall
                self._progress(overall)

        return report


def analyze(
    source: BinaryIO,
    info: MediaInfo,
    config: JobConfig,
    *,
    video: VideoAnalyzer,
    audio: AudioAnalyzer,
    progress: Progress,
) -> AnalysisResult:
    """Uruchamia analizatory tylko dla wybranych kategorii (rozdz. 7.2)."""
    result = AnalysisResult()
    frame_ms: list[int] = []
    progress(0.0)
    run_video = info.video_codec != VideoCodec.BRAK and bool(config.categories & VIDEO_CATEGORIES)
    run_audio = Category.GLOS in config.categories and info.audio_codec is not None
    phases = _Phases(progress, int(run_video) + int(run_audio))
    if run_video:
        report = _reporter(info, phases.next())
        video.begin(info, config)
        source.seek(0)
        with av.open(source) as container:
            stream = _video_stream(container)
            fps = float(info.fps) if info.fps else 25.0
            for index, frame in enumerate(container.decode(stream)):
                # Czas prezentacji klatki; bez znacznika czasu zakładamy stałe fps.
                seconds = frame.time if frame.time is not None else index / fps
                frame_ms.append(round(seconds * 1000))
                video.process(index, frame.to_ndarray(format="rgb24"))
                report(index + 1)
        result.tracks = video.finish()
    if run_audio:
        source.seek(0)
        result.segments = audio.analyze(
            source,
            info,
            config,
            phases.next(),
            VisualContext(tuple(result.tracks), tuple(frame_ms)),
        )
    source.seek(0)
    progress(1.0)
    return result


def _boxes_by_frame(tracks: list[Track]) -> dict[int, list[Box]]:
    by_frame: dict[int, list[Box]] = defaultdict(list)
    for track in tracks:
        if track.enabled:
            for box in track.boxes:
                by_frame[box.frame].append(box)
    return by_frame


def _masked(
    frame: av.VideoFrame, boxes: list[Box], style: MaskStyle, fmt: str, bit_depth: int
) -> av.VideoFrame:
    data = frame.to_ndarray(format=fmt)
    h, w = frame.height, frame.width
    quarter = (h // 2) * (w // 2)
    flat = data.reshape(-1)
    y = flat[: h * w].reshape(h, w)
    u = flat[h * w : h * w + quarter].reshape(h // 2, w // 2)
    v = flat[h * w + quarter : h * w + 2 * quarter].reshape(h // 2, w // 2)
    for box in boxes:
        rect = masks.expand(box, w, h)
        if rect is not None:
            masks.apply((y, u, v), rect, style, box.h, bit_depth)
    return av.VideoFrame.from_ndarray(data, format=fmt)


# Udział obrazu w postępie renderu, gdy dźwięk jest przetwarzany (reszta to dźwięk).
VIDEO_SHARE = 0.8
# Gdy trzeba zmieniać głos (długo i bez obrazu), konwersja ma własny początek skali postępu.
VOICE_SHARE = 0.2


@dataclass
class _AudioJob:
    """Dźwięk już zmieniony w pamięci (przed obrazem), gotowy do zakodowania."""

    codec: AudioCodec
    audio: audio_render.DecodedAudio
    progress: Progress
    # Fragment skali postępu zajmowany przez obraz i początek skali dla reszty dźwięku
    # (``None``: obraz sięga końca skali, a po nim nie ma już czego raportować).
    video_start: float = 0.0
    video_share: float = VIDEO_SHARE
    tail_start: float | None = VIDEO_SHARE


def _scaled(progress: Progress, start: float, share: float) -> Progress:
    return lambda value: progress(min(start + share * min(max(value, 0.0), 1.0), 0.99))


def _audio_job(
    source: BinaryIO,
    info: MediaInfo,
    progress: Progress,
    segments: list[SpeechSegment] | None,
    audio_redaction: AudioRedaction,
    voice: Callable[[], VoiceConverter] | None,
    settings: AudioSettings | None,
) -> _AudioJob | None:
    """Dekoduje i zmienia dźwięk przed kodowaniem obrazu, żeby błąd (np. ładowania modelu
    głosu) nie kosztował całego renderu obrazu. Zmiany głosu zaczynają się dopiero tu."""
    if segments is None or info.audio_codec is None:
        return None
    if settings is None:
        raise ValueError("Przy zmienianym dźwięku wymagane są ustawienia audio (audio_settings)")
    edit = audio_render.plan_edit(segments, audio_redaction, settings)
    if edit.converted and voice is None:
        # Pominięcie zmiany głosu ujawniłoby osoby postronne.
        raise RuntimeError("Brak konwertera głosu, a w nagraniu są osoby postronne")
    if not edit.redacted and not edit.converted:
        # Nic do zmiany (np. sama mowa reportera): dźwięk zostaje skopiowany bez kodowania.
        return None
    audio = audio_render.decode_audio(source)
    if audio is None:
        return None
    converter = voice() if edit.converted and voice else None
    # Postęp rośnie tylko: z obrazem i zmianą głosu konwersja (długa, z licznymi znakami
    # życia) zajmuje 0-20%, a obraz resztę; bez zmiany głosu obraz ma 0-80%, a dźwięk 80-100%;
    # bez obrazu (MP3) konwersja to 0-80%, a zapis 80-100%.
    has_video = info.video_codec != VideoCodec.BRAK
    if not has_video:
        convert_start, convert_share, job_bands = 0.0, VIDEO_SHARE, (0.0, 0.0, VIDEO_SHARE)
    elif edit.converted:
        convert_start, convert_share = 0.0, VOICE_SHARE
        job_bands = (VOICE_SHARE, 1 - VOICE_SHARE, None)
    else:
        convert_start, convert_share, job_bands = 0.0, 0.0, (0.0, VIDEO_SHARE, VIDEO_SHARE)
    samples = audio_render.apply(
        audio.samples,
        audio.rate,
        edit,
        converter,
        settings,
        _scaled(progress, convert_start, convert_share),
    )
    return _AudioJob(info.audio_codec, replace(audio, samples=samples), progress, *job_bands)


def render(
    source: BinaryIO,
    info: MediaInfo,
    tracks: list[Track],
    style: MaskStyle,
    dst: Path,
    *,
    preset: str,
    progress: Progress,
    segments: list[SpeechSegment] | None = None,
    audio_redaction: AudioRedaction = AudioRedaction.BIP,
    voice: Callable[[], VoiceConverter] | None = None,
    audio_settings: AudioSettings | None = None,
) -> None:
    """Zapisuje wynik do ``dst`` atomowo (przez plik ``.part``).

    ``segments is None`` (kategoria Głos wyłączona): dźwięk jest kopiowany pakietami. Inaczej
    dźwięk jest dekodowany do pamięci, zmieniany (bip lub cisza na wyciętych słowach, zmiana
    głosu osób postronnych przez ``voice``) i kodowany w kodeku i parametrach wejścia.
    Wtedy ``audio_settings`` jest wymagane (ustawienia ma podać wywołujący, nie ma domyślnych)."""
    part = dst.with_suffix(dst.suffix + ".part")
    dst.parent.mkdir(parents=True, exist_ok=True)
    try:
        source.seek(0)
        job = _audio_job(source, info, progress, segments, audio_redaction, voice, audio_settings)
        source.seek(0)
        video_progress = (
            _scaled(progress, job.video_start, job.video_share)
            if job
            else _scaled(progress, 0.0, 1.0)
        )
        report = _reporter(info, video_progress)
        with av.open(source) as inp, av.open(str(part), "w", format=_MUXERS[info.container]) as out:
            _render(inp, out, info, tracks, style, preset, report, job)
        os.replace(part, dst)
    except BaseException:
        part.unlink(missing_ok=True)
        raise
    finally:
        source.seek(0)
    progress(1.0)


_COLOUR_PROPERTIES = ("color_primaries", "color_trc", "colorspace", "color_range")


def _mux_audio_until(out, pending: deque, seconds: float | None) -> None:
    """Zapisuje zakodowane pakiety dźwięku, które zaczynają się nie później niż ``seconds``."""
    while seconds is not None and pending and pending[0].pts * pending[0].time_base <= seconds:
        out.mux(pending.popleft())


def _render(inp, out, info, tracks, style, preset, report, job: _AudioJob | None = None) -> None:
    in_video = _video_stream(inp) if info.video_codec != VideoCodec.BRAK else None
    in_audio = inp.streams.audio[0] if inp.streams.audio else None
    out_audio = None
    if job is not None:
        out_audio = audio_render.add_encoder(out, job.codec, job.audio)
    elif in_audio is not None:
        out_audio = out.add_stream_from_template(in_audio)

    out_video = None
    fmt, bit_depth = "yuv420p", 8
    if in_video is not None:
        bit_depth = info.bit_depth or 8
        fmt = "yuv420p" if bit_depth <= 8 else "yuv420p10le"
        encoder, options = _ENCODERS[info.video_codec]
        rate = in_video.average_rate or in_video.guessed_rate
        out_video = out.add_stream(encoder, rate=rate, options={**options, "preset": preset})
        out_video.width, out_video.height, out_video.pix_fmt = info.width, info.height, fmt
        # Ta sama podstawa czasu co wejście: pts klatek bez zaokrągleń (zmienne fps).
        out_video.time_base = in_video.time_base
        out_video.codec_context.time_base = in_video.time_base
        # Barwy jak w źródle (np. HDR BT.2020/HLG z iPhone'a, pełny zakres z telefonu).
        for name in _COLOUR_PROPERTIES:
            setattr(out_video.codec_context, name, getattr(in_video.codec_context, name))
        if info.video_codec == VideoCodec.H265:
            out_video.codec_tag = "hvc1"
        if info.rotation:
            out_video.set_display_rotation(info.rotation)

    by_frame = _boxes_by_frame(tracks)
    index = 0
    # Przy zmienianym dźwięku pakiety wejścia nie są kopiowane: zakodowane pakiety nowego
    # dźwięku (małe) są mieszane z obrazem według czasu.
    pending = (
        deque(audio_render.encode_audio(out_audio, job.audio.samples, job.audio.lead))
        if job
        else deque()
    )
    selected = [s for s in (in_video, None if job else in_audio) if s is not None]
    for packet in inp.demux(selected) if selected else ():
        if packet.stream is in_audio:
            if packet.dts is not None:
                packet.stream = out_audio
                out.mux(packet)
            continue
        for frame in packet.decode():
            boxes = by_frame.get(index)
            if boxes:
                new = _masked(frame, boxes, style, fmt, bit_depth)
            else:
                new = frame.reformat(format=fmt) if frame.format.name != fmt else frame
            new.pts, new.time_base = frame.pts, frame.time_base
            new.pict_type = av.video.frame.PictureType.NONE
            out.mux(out_video.encode(new))
            _mux_audio_until(out, pending, frame.time)
            index += 1
            report(index)
    if out_video is not None:
        out.mux(out_video.encode())
    # Reszta zakodowanego dźwięku zawsze trafia do pliku; postęp tylko, gdy ma swoje pasmo.
    total = len(pending) or 1
    while pending:
        out.mux(pending.popleft())
        if job is not None and job.tail_start is not None:
            tail = job.tail_start
            job.progress(tail + (1 - tail) * (1 - len(pending) / total) * 0.99)
