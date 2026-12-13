"""Podglądy widoku przeglądu (WF-24, NF-18): MP4 H.264 + AAC odtwarzany w każdej przeglądarce."""

import io
from fractions import Fraction
from pathlib import Path

import av
import numpy as np
import pytest

from velum_engine.audio.settings import AudioSettings
from velum_engine.contract import (
    AudioRedaction,
    Box,
    Category,
    JobConfig,
    Language,
    MaskStyle,
    SpeechSegment,
    Track,
    TrackCategory,
    Word,
)
from velum_engine.media import probe
from velum_engine.preview import (
    PassthroughAudioRedactor,
    SpeechAudioRedactor,
    preview_size,
    render_previews,
)
from velum_engine.testing import make_media


def _source(**kwargs) -> io.BytesIO:
    buf = io.BytesIO()
    make_media(buf, **kwargs)
    buf.seek(0)
    return buf


def _render(source, tracks=(), *, original=True, result=True):
    info = probe(source)
    outputs = {
        "original": io.BytesIO() if original else None,
        "result": io.BytesIO() if result else None,
    }
    times = render_previews(
        source,
        info,
        list(tracks),
        original=outputs["original"],
        result=outputs["result"],
        redactor=PassthroughAudioRedactor(),
    )
    for out in outputs.values():
        if out is not None:
            out.seek(0)
    return info, times, outputs


def _streams(data: io.BytesIO) -> tuple[str, dict]:
    data.seek(0)
    with av.open(data) as container:
        video = container.streams.video[0] if container.streams.video else None
        audio = container.streams.audio[0] if container.streams.audio else None
        frames = sum(1 for _ in container.decode(video=0)) if video else 0
        out = {
            "format": container.format.name,
            "video": video.codec_context.name if video else None,
            "audio": audio.codec_context.name if audio else None,
            "size": (video.width, video.height) if video else None,
            "frames": frames,
        }
    data.seek(0)
    return out["format"], out


def test_preview_size_keeps_aspect_and_even():
    assert preview_size(3840, 2160) == (1280, 720)
    assert preview_size(1280, 720) == (1280, 720)
    assert preview_size(1080, 1920) == (720, 1280)
    assert preview_size(1442, 1080) == (1280, 958)


def test_preview_original_is_h264_aac_mp4_same_frame_count():
    info, times, outputs = _render(_source(frames=30))

    fmt, streams = _streams(outputs["original"])
    assert "mp4" in fmt
    assert (streams["video"], streams["audio"]) == ("h264", "aac")
    assert streams["frames"] == info.frame_count == 30
    assert streams["size"] == (1280, 720)
    assert len(times) == 30 and times[0] == 0 and times == sorted(times)
    assert times[1] == 40  # 25 kl/s


def test_preview_from_h265_mov_4k():
    source = _source(fmt="mov", video="libx265", width=3840, height=2160, frames=6)

    info, _times, outputs = _render(source, result=False)

    _fmt, streams = _streams(outputs["original"])
    assert streams["video"] == "h264"
    assert streams["size"] == (1280, 720)
    assert streams["frames"] == 6
    assert outputs["result"] is None


def test_preview_keeps_rotation():
    source = _source(rotation=90, frames=5)

    info, _times, outputs = _render(source)

    assert probe(outputs["original"]).rotation == info.rotation == 90


def test_preview_variable_frame_rate_times():
    source = _source(pts=[0, 40, 120, 160, 280], fps=Fraction(25))

    _info, times, _outputs = _render(source, result=False)

    assert times == [0, 40, 120, 160, 280]


def test_preview_result_has_masks():
    face = Track(TrackCategory.TWARZ, [Box(f, 400, 200, 200, 200) for f in range(10)], 0.9)
    off = Track(TrackCategory.TWARZ, [Box(f, 900, 400, 100, 100) for f in range(10)], 0.9)
    off.enabled = False
    source = _source(frames=10, width=1920, height=1080)

    _info, _times, outputs = _render(source, [face, off])

    with av.open(outputs["result"]) as container:
        frame = next(container.decode(video=0))
        luma = frame.to_ndarray(format="yuv420p")[: frame.height]
    scale = 1280 / 1920
    inside = luma[int(220 * scale) : int(380 * scale), int(420 * scale) : int(580 * scale)]
    assert np.abs(inside.astype(int) - 16).max() <= 4
    disabled = luma[int(420 * scale) : int(480 * scale), int(920 * scale) : int(980 * scale)]
    assert np.abs(disabled.astype(int) - 96).max() <= 6
    with av.open(outputs["original"]) as container:
        frame = next(container.decode(video=0))
        original = frame.to_ndarray(format="yuv420p")[: frame.height]
    assert (
        np.abs(
            original[
                int(220 * scale) : int(380 * scale), int(420 * scale) : int(580 * scale)
            ].astype(int)
            - 96
        ).max()
        <= 6
    )


def test_preview_mp3_is_audio_only_m4a():
    source = _source(fmt="mp3", video=None, audio="libmp3lame")

    _info, times, outputs = _render(source)

    _fmt, streams = _streams(outputs["original"])
    assert (streams["video"], streams["audio"]) == (None, "aac")
    assert times == []


def test_preview_without_audio_track():
    _info, _times, outputs = _render(_source(audio=None, frames=5))

    _fmt, streams = _streams(outputs["result"])
    assert streams["audio"] is None and streams["frames"] == 5


class RestrictedWriter(io.RawIOBase):
    """Jak ``SealedWriter`` w sejfie: powrót tylko do pierwszego MiB albo dopisanie na końcu."""

    def __init__(self) -> None:
        super().__init__()
        self.data = bytearray()
        self.pos = 0

    def writable(self) -> bool:
        return True

    def seekable(self) -> bool:
        return True

    def tell(self) -> int:
        return self.pos

    def seek(self, offset, whence=io.SEEK_SET):
        self.pos = {io.SEEK_SET: 0, io.SEEK_CUR: self.pos, io.SEEK_END: len(self.data)}[
            whence
        ] + offset
        return self.pos

    def write(self, b):
        b = bytes(b)
        if self.pos < len(self.data) and self.pos + len(b) > 1024 * 1024:
            raise OSError("powrót do zaszyfrowanej części")
        self.data[self.pos : self.pos + len(b)] = b
        self.pos += len(b)
        return len(b)


def _noise(i: int) -> np.ndarray:
    return np.random.default_rng(i).integers(0, 255, (1080, 1920, 3), dtype=np.uint8)


@pytest.mark.parametrize("frames", [5, 40])
def test_preview_muxer_only_patches_file_start(frames):
    """Szum nie daje się skompresować, więc plik ma kilka MiB i muxer musi wrócić daleko."""
    source = _source(frames=frames, width=1920, height=1080, pattern=_noise)
    info = probe(source)
    out = RestrictedWriter()

    render_previews(
        source, info, [], original=out, result=None, redactor=PassthroughAudioRedactor()
    )

    assert probe(io.BytesIO(bytes(out.data))).frame_count == frames
    if frames == 40:
        assert len(out.data) > 3 * 1024 * 1024


# --- Dźwięk podglądu wyniku jak w renderze (M5) ---------------------------------------------


def _speech_config(*categories, redaction=AudioRedaction.CISZA) -> JobConfig:
    return JobConfig(
        categories=frozenset(categories),
        text_strict_mode=False,
        language=Language.PL,
        reporter_ids=(),
        mask_style=MaskStyle.WYPELNIENIE,
        audio_redaction=redaction,
    )


class _SilentVoice:
    def __init__(self):
        self.calls = 0

    def convert(self, mono16k, speaker):
        self.calls += 1
        return np.zeros_like(mono16k)


def _result_audio(segments, config, voice=None):
    """Render podglądu wyniku z ``SpeechAudioRedactor``; zwraca (próbki mono, częstotliwość,
    liczba wczytań konwertera)."""
    source = _source(frames=50)
    info = probe(source)
    loads = []

    def factory():
        loads.append(1)
        return voice or _SilentVoice()

    redactor = SpeechAudioRedactor(AudioSettings(models_dir=Path(".")), factory)
    result = io.BytesIO()
    render_previews(
        source,
        info,
        [],
        original=None,
        result=result,
        redactor=redactor,
        segments=segments,
        config=config,
    )
    result.seek(0)
    with av.open(result) as container:
        rate = container.streams.audio[0].codec_context.sample_rate
        chunks = [f.to_ndarray().mean(axis=0) for f in container.decode(audio=0)]
    return np.concatenate(chunks), rate, len(loads)


def _rms(samples, rate, start_ms, end_ms) -> float:
    part = samples[start_ms * rate // 1000 : end_ms * rate // 1000]
    return float(np.sqrt(np.mean(part**2)))


def _reporter_with_cut_word() -> list[SpeechSegment]:
    word = Word("Kowalski", 800, 1200, is_pii=True, pii_type="nazwisko", redacted=True)
    return [SpeechSegment("SPEAKER_00", True, 0, 2000, [word], Language.PL)]


def test_speech_redactor_cuts_redacted_words():
    samples, rate, loads = _result_audio(_reporter_with_cut_word(), _speech_config(Category.GLOS))

    # Słowo (z poszerzeniem 40 ms) jest wyciszone, reszta mowy reportera zostaje.
    assert _rms(samples, rate, 850, 1150) < 0.005
    assert _rms(samples, rate, 200, 600) > 0.03
    assert _rms(samples, rate, 1400, 1800) > 0.03
    assert loads == 0  # sam reporter: model zmiany głosu nie jest potrzebny


def test_speech_redactor_changes_bystander_voice():
    voice = _SilentVoice()
    segments = [SpeechSegment("SPEAKER_01", False, 500, 1500, [Word("dzień", 500, 900)])]

    samples, rate, loads = _result_audio(segments, _speech_config(Category.GLOS), voice)

    assert loads == 1 and voice.calls >= 1
    assert _rms(samples, rate, 600, 1400) < 0.005
    assert _rms(samples, rate, 100, 400) > 0.03


def test_speech_redactor_keeps_audio_without_voice_category():
    samples, rate, loads = _result_audio(_reporter_with_cut_word(), _speech_config(Category.TWARZE))

    assert _rms(samples, rate, 850, 1150) > 0.03
    assert loads == 0
