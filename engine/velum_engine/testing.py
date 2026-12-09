"""Generator krótkich materiałów do testów (bez CLI ffmpeg, tylko PyAV)."""

from collections.abc import Callable
from fractions import Fraction
from pathlib import Path
from typing import BinaryIO

import av
import numpy as np

AUDIO_RATE = 48_000
AUDIO_FRAME = 1024
PTS_TIME_BASE = Fraction(1, 1000)


def default_pattern(width: int, height: int) -> Callable[[int], np.ndarray]:
    """Szare tło z jasnym prostokątem przesuwanym o 4 px na klatkę."""

    def frame(i: int) -> np.ndarray:
        rgb = np.full((height, width, 3), 96, np.uint8)
        side = max(16, min(width, height) // 8)
        x = (i * 4) % max(1, width - side)
        rgb[side : 2 * side, x : x + side] = 230
        return rgb

    return frame


def make_media(
    dst: BinaryIO | Path,
    *,
    fmt: str = "mp4",
    video: str | None = "libx264",
    audio: str | None = "aac",
    width: int = 1280,
    height: int = 720,
    fps: Fraction = Fraction(25),
    frames: int = 25,
    pix_fmt: str = "yuv420p",
    rotation: int = 0,
    pts: list[int] | None = None,
    metadata: dict[str, str] | None = None,
    attached_pic: bool = False,
    audio_streams: int = 1,
    video_streams: int = 1,
    pattern: Callable[[int], np.ndarray] | None = None,
    tone_hz: float = 440,
    audio_rate: int = AUDIO_RATE,
    audio_layout: str = "stereo",
) -> None:
    """Zapisuje materiał testowy; ``pts`` (w ms) pozwala zbudować zmienną liczbę klatek/s,
    a ``tone_hz`` to częstotliwość sinusa w ścieżce dźwiękowej o częstotliwości
    próbkowania ``audio_rate`` i układzie kanałów ``audio_layout``."""
    pattern = pattern or default_pattern(width, height)
    duration_s = (pts[-1] / 1000 + 1 / fps) if pts else frames / fps
    with av.open(dst, "w", format=fmt) as out:
        if metadata:
            out.metadata.update(metadata)
        videos = []
        if video:
            for _ in range(video_streams):
                stream = out.add_stream(video, rate=fps)
                stream.width, stream.height, stream.pix_fmt = width, height, pix_fmt
                if pts:
                    stream.time_base = PTS_TIME_BASE
                    # Bez tego koder zaokrągla czasy do siatki 1/fps i gubi klatki (np. 130 ms).
                    stream.codec_context.time_base = PTS_TIME_BASE
                if rotation:
                    stream.set_display_rotation(rotation)
                videos.append(stream)
        audios = []
        if audio:
            for _ in range(audio_streams):
                stream = out.add_stream(audio, rate=audio_rate)
                stream.layout = audio_layout
                audios.append(stream)
        cover = None
        if attached_pic:
            cover = out.add_stream("mjpeg")
            cover.width, cover.height, cover.pix_fmt = 64, 64, "yuvj420p"
            cover.disposition = av.stream.Disposition.attached_pic

        for stream in videos:
            count = len(pts) if pts else frames
            for i in range(count):
                frame = av.VideoFrame.from_ndarray(pattern(i), format="rgb24")
                if pts:
                    frame.pts, frame.time_base = pts[i], PTS_TIME_BASE
                else:
                    frame.pts, frame.time_base = i, 1 / fps
                out.mux(stream.encode(frame.reformat(format=pix_fmt)))
            out.mux(stream.encode())

        samples = int(duration_s * audio_rate)
        channels = len(av.AudioLayout(audio_layout).channels)
        for stream in audios:
            t = 0
            while t < samples:
                n = min(AUDIO_FRAME, samples - t)
                tone = 0.1 * np.sin(2 * np.pi * tone_hz * (np.arange(t, t + n) / audio_rate))
                planes = np.stack([tone] * channels).astype(np.float32)
                frame = av.AudioFrame.from_ndarray(planes, format="fltp", layout=audio_layout)
                frame.sample_rate, frame.pts = audio_rate, t
                out.mux(stream.encode(frame))
                t += n
            out.mux(stream.encode())

        if cover is not None:
            picture = av.VideoFrame.from_ndarray(np.zeros((64, 64, 3), np.uint8), format="rgb24")
            out.mux(cover.encode(picture.reformat(format="yuvj420p")))
            out.mux(cover.encode())
