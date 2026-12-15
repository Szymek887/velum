"""Kontrakt silnika: struktury danych wymieniane z backendem i modułami analizy (rozdz. 7.1).

Moduły wizji (M4) i mowy (M5) zwracają ``Track`` i ``SpeechSegment``; backend zapisuje je
w bazie, a render nakłada maski z ``Track``. Wartości enumów są dosłownie takie jak w
specyfikacji, bo trafiają do bazy i API.
"""

from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum
from fractions import Fraction
from typing import Any

import numpy as np


class Category(StrEnum):
    TWARZE = "twarze"
    TEKST = "tekst"
    GLOS = "glos"


class TrackCategory(StrEnum):
    TWARZ = "twarz"
    TABLICA = "tablica"
    TEKST = "tekst"
    RECZNIE = "recznie"


class TrackSource(StrEnum):
    AUTO = "auto"
    REDAKTOR = "redaktor"


class TrackingState(StrEnum):
    """Stan śledzenia zleconego przez redaktora (ręczna maska, wydłużenie zakresu)."""

    W_TOKU = "w_toku"
    GOTOWE = "gotowe"
    BLAD = "blad"


class Language(StrEnum):
    PL = "pl"
    EN = "en"
    AUTO = "auto"


class Container(StrEnum):
    MP4 = "mp4"
    MOV = "mov"
    MP3 = "mp3"


class VideoCodec(StrEnum):
    H264 = "h264"
    H265 = "h265"
    BRAK = "brak"


class AudioCodec(StrEnum):
    AAC = "aac"
    MP3 = "mp3"


class MaskStyle(StrEnum):
    WYPELNIENIE = "wypelnienie"
    PIKSELIZACJA = "pikselizacja"


class AudioRedaction(StrEnum):
    BIP = "bip"
    CISZA = "cisza"


# Postęp przetwarzania od 0 do 1.
Progress = Callable[[float], None]


@dataclass(frozen=True)
class MediaInfo:
    """Parametry materiału odczytane z pliku (nie z deklaracji klienta)."""

    container: Container
    video_codec: VideoCodec
    audio_codec: AudioCodec | None
    width: int | None
    height: int | None
    rotation: int
    fps: Fraction | None
    frame_count: int | None
    duration_s: float
    bit_depth: int | None

    def to_json(self) -> dict[str, Any]:
        return {
            "container": self.container.value,
            "video_codec": self.video_codec.value,
            "audio_codec": self.audio_codec.value if self.audio_codec else None,
            "width": self.width,
            "height": self.height,
            "rotation": self.rotation,
            "fps": [self.fps.numerator, self.fps.denominator] if self.fps else None,
            "frame_count": self.frame_count,
            "duration_s": self.duration_s,
            "bit_depth": self.bit_depth,
        }

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> "MediaInfo":
        fps = data["fps"]
        audio = data["audio_codec"]
        return cls(
            container=Container(data["container"]),
            video_codec=VideoCodec(data["video_codec"]),
            audio_codec=AudioCodec(audio) if audio else None,
            width=data["width"],
            height=data["height"],
            rotation=data["rotation"],
            fps=Fraction(*fps) if fps else None,
            frame_count=data["frame_count"],
            duration_s=data["duration_s"],
            bit_depth=data["bit_depth"],
        )


@dataclass(frozen=True, eq=False)
class ReporterProfile:
    """Wektory cech reportera: ``face`` ma kształt ``(n, 512)`` (ArcFace, wiersze
    znormalizowane); ``voice`` dochodzi w M5."""

    id: int
    face: np.ndarray
    voice: np.ndarray | None = None


@dataclass(frozen=True)
class JobConfig:
    categories: frozenset[Category]
    text_strict_mode: bool
    language: Language
    reporter_ids: tuple[int, ...]
    mask_style: MaskStyle
    audio_redaction: AudioRedaction
    # Profile reporterów z ``reporter_ids`` (wektory odszyfrowane przez backend).
    reporters: tuple[ReporterProfile, ...] = ()


@dataclass(frozen=True)
class Box:
    """Położenie obiektu w klatce o numerze ``frame`` (od 0, w kolejności dekodowania)."""

    frame: int
    x: int
    y: int
    w: int
    h: int


@dataclass
class Track:
    category: TrackCategory
    boxes: list[Box]
    confidence: float
    is_reporter: bool = False
    needs_review: bool = False
    enabled: bool = True
    source: TrackSource = TrackSource.AUTO


@dataclass
class Word:
    text: str
    start_ms: int
    end_ms: int
    is_pii: bool = False
    pii_type: str | None = None
    redacted: bool = False
    # Zmienione ręcznie przez redaktora (WF-25); ``is_pii`` zostaje wynikiem analizy.
    edited: bool = False
    # Pewność rozpoznania słowa (0-1); nie trafia do API przeglądu, służy regule „niezrozumiałe”.
    probability: float | None = None


@dataclass
class SpeechSegment:
    speaker: str
    is_reporter: bool
    start_ms: int
    end_ms: int
    words: list[Word] = field(default_factory=list)
    # Język rozpoznany w segmencie (``pl`` albo ``en``) po analizie mowy.
    language: Language | None = None


@dataclass(frozen=True)
class VisualContext:
    """Wynik analizy obrazu przekazywany analizie mowy (dopasowanie głosu do twarzy).

    ``frame_ms[i]`` to czas prezentacji klatki ``i`` w ms (z ``frame.time``), więc zmienne
    fps nie przesuwa dopasowania; numeracja klatek jak w ``Box.frame``."""

    tracks: tuple[Track, ...] = ()
    frame_ms: tuple[int, ...] = ()


# Pusty kontekst: domyślna wartość parametru ``visual`` (bez wywołania w argumencie).
NO_VISUAL = VisualContext()


@dataclass
class AnalysisResult:
    tracks: list[Track] = field(default_factory=list)
    segments: list[SpeechSegment] = field(default_factory=list)
