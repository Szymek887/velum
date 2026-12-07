"""Odczyt parametrów materiału i walidacja wymagań WF-05.

Parametry pochodzą z zawartości pliku, nie z deklaracji klienta ani z rozszerzenia nazwy.
Źródłem jest dowolny obiekt plikowy z ``seek`` (np. czytnik odszyfrowujący sejf), więc
jawna treść nie musi trafiać na dysk.
"""

import logging
from fractions import Fraction
from typing import BinaryIO

import av

from velum_engine.contract import AudioCodec, Container, MediaInfo, VideoCodec

logger = logging.getLogger(__name__)

EXTENSIONS: dict[Container, str] = {
    Container.MP4: "mp4",
    Container.MOV: "mov",
    Container.MP3: "mp3",
}

MAX_DURATION_S = 1800
SHORT_SIDE = (720, 2160)
LONG_SIDE = (1280, 3840)

_VIDEO_CODECS = {"h264": VideoCodec.H264, "hevc": VideoCodec.H265}
_AUDIO_CODECS = {"aac": AudioCodec.AAC, "mp3": AudioCodec.MP3, "mp3float": AudioCodec.MP3}
_ISO_FORMAT = "mov,mp4,m4a,3gp,3g2,mj2"
_QUICKTIME_BRAND = "qt  "

MESSAGES = {
    "unreadable": (
        "Nie udało się odczytać pliku. Plik jest uszkodzony albo ma nieobsługiwany format."
    ),
    "format": "Nieobsługiwany format pliku. Dozwolone: MP4, MOV, MP3.",
    "no_video": "Plik nie zawiera ścieżki obrazu.",
    "streams": "Plik zawiera więcej niż jedną ścieżkę obrazu lub dźwięku.",
    "video_codec": "Nieobsługiwany kodek obrazu ({name}). Dozwolone: H.264, H.265.",
    "audio_codec": (
        "Nieobsługiwany kodek dźwięku ({name}). Dozwolone: AAC w MP4 i MOV, MP3 w plikach MP3."
    ),
    "resolution": "Rozdzielczość {w}×{h} jest poza zakresem 720p–4K.",
    "odd_resolution": (
        "Rozdzielczość {w}×{h} ma nieparzysty wymiar. Obsługiwane są tylko parzyste wymiary."
    ),
    "duration": "Materiał trwa {mm}:{ss:02d}, a dozwolone jest najwyżej 30 min.",
}


class MediaRejected(Exception):
    """Materiał niezgodny z WF-05; ``message`` jest gotowym komunikatem dla użytkownika."""

    def __init__(self, code: str, **params: object) -> None:
        self.code = code
        self.message = MESSAGES[code].format(**params)
        super().__init__(self.message)


def _container(fmt: av.container.InputContainer) -> Container:
    name = fmt.format.name
    if name == _ISO_FORMAT:
        brand = fmt.metadata.get("major_brand", "")
        return Container.MOV if brand == _QUICKTIME_BRAND else Container.MP4
    if name == "mp3":
        return Container.MP3
    raise MediaRejected("format")


def _codec_name(stream: av.stream.Stream) -> str:
    return stream.codec_context.name


def _duration(fmt: av.container.InputContainer, streams: list[av.stream.Stream]) -> float:
    if fmt.duration is not None:
        return fmt.duration / av.time_base
    lengths = [float(s.duration * s.time_base) for s in streams if s.duration and s.time_base]
    return max(lengths, default=0.0)


def probe(src: BinaryIO) -> MediaInfo:
    """Odczytuje parametry materiału; zawsze przewija źródło na początek.

    Plik pochodzi od użytkownika, więc każdy nieoczekiwany błąd odczytu (nie tylko błąd
    FFmpeg) oznacza plik uszkodzony albo nieobsługiwany, a nie błąd serwera.
    """
    src.seek(0)
    try:
        try:
            fmt = av.open(src)
        except (av.FFmpegError, ValueError, OverflowError, UnicodeError):
            raise MediaRejected("unreadable") from None
        with fmt:
            try:
                return _inspect(fmt)
            except MediaRejected:
                raise
            except (av.FFmpegError, ValueError, OverflowError, UnicodeError, ZeroDivisionError):
                logger.warning("Nieoczekiwany błąd odczytu parametrów materiału", exc_info=True)
                raise MediaRejected("unreadable") from None
    finally:
        src.seek(0)


def _inspect(fmt: av.container.InputContainer) -> MediaInfo:
    container = _container(fmt)
    videos = [
        s for s in fmt.streams.video if not s.disposition & av.stream.Disposition.attached_pic
    ]
    audios = list(fmt.streams.audio)
    duration = _duration(fmt, videos + audios)

    if container == Container.MP3:
        if videos or len(audios) != 1:
            raise MediaRejected("streams")
        audio_codec = _AUDIO_CODECS.get(_codec_name(audios[0]))
        if audio_codec != AudioCodec.MP3:
            raise MediaRejected("audio_codec", name=_codec_name(audios[0]))
        return MediaInfo(
            container=container,
            video_codec=VideoCodec.BRAK,
            audio_codec=audio_codec,
            width=None,
            height=None,
            rotation=0,
            fps=None,
            frame_count=None,
            duration_s=duration,
            bit_depth=None,
        )

    if not videos:
        raise MediaRejected("no_video")
    if len(videos) > 1 or len(audios) > 1:
        raise MediaRejected("streams")
    video = videos[0]
    video_codec = _VIDEO_CODECS.get(_codec_name(video))
    if video_codec is None:
        raise MediaRejected("video_codec", name=_codec_name(video))
    audio_codec = None
    if audios:
        audio_codec = _AUDIO_CODECS.get(_codec_name(audios[0]))
        if audio_codec != AudioCodec.AAC:
            raise MediaRejected("audio_codec", name=_codec_name(audios[0]))

    try:
        first = next(fmt.decode(video))
    except (av.FFmpegError, StopIteration):
        raise MediaRejected("unreadable") from None
    fps = Fraction(video.average_rate) if video.average_rate else None
    frame_count = video.frames or (round(duration * fps) if fps else None)
    pix_fmt = video.codec_context.format
    return MediaInfo(
        container=container,
        video_codec=video_codec,
        audio_codec=audio_codec,
        width=video.codec_context.width,
        height=video.codec_context.height,
        rotation=int(round(first.rotation)) % 360,
        fps=fps,
        frame_count=frame_count,
        duration_s=duration,
        bit_depth=pix_fmt.components[0].bits if pix_fmt else None,
    )


def validate(info: MediaInfo) -> None:
    """Rzuca ``MediaRejected``, jeśli rozdzielczość lub długość jest poza zakresem WF-05."""
    if info.width is not None and info.height is not None:
        short, long = sorted((info.width, info.height))
        if not (SHORT_SIDE[0] <= short <= SHORT_SIDE[1] and LONG_SIDE[0] <= long <= LONG_SIDE[1]):
            raise MediaRejected("resolution", w=info.width, h=info.height)
        # Wynik w 4:2:0 (H.264/H.265) wymaga parzystych wymiarów; odrzucamy od razu,
        # a nie dopiero przy renderze po przeglądzie.
        if info.width % 2 or info.height % 2:
            raise MediaRejected("odd_resolution", w=info.width, h=info.height)
    seconds = round(info.duration_s)
    if seconds > MAX_DURATION_S:
        raise MediaRejected("duration", mm=seconds // 60, ss=seconds % 60)
