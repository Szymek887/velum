from fractions import Fraction

import numpy as np

from velum_engine.analyzers import NullAudioAnalyzer, NullVideoAnalyzer
from velum_engine.contract import (
    AudioCodec,
    AudioRedaction,
    Category,
    Container,
    JobConfig,
    Language,
    MaskStyle,
    MediaInfo,
    SpeechSegment,
    TrackCategory,
    TrackSource,
    VideoCodec,
    Word,
)


def _info() -> MediaInfo:
    return MediaInfo(
        container=Container.MP4,
        video_codec=VideoCodec.H264,
        audio_codec=AudioCodec.AAC,
        width=1920,
        height=1080,
        rotation=90,
        fps=Fraction(30000, 1001),
        frame_count=1798,
        duration_s=59.99,
        bit_depth=8,
    )


def _config() -> JobConfig:
    return JobConfig(
        categories=frozenset(Category),
        text_strict_mode=False,
        language=Language.AUTO,
        reporter_ids=(),
        mask_style=MaskStyle.WYPELNIENIE,
        audio_redaction=AudioRedaction.BIP,
    )


def test_media_info_json_roundtrip():
    info = _info()
    assert MediaInfo.from_json(info.to_json()) == info


def test_media_info_json_roundtrip_for_mp3():
    info = MediaInfo(
        container=Container.MP3,
        video_codec=VideoCodec.BRAK,
        audio_codec=AudioCodec.MP3,
        width=None,
        height=None,
        rotation=0,
        fps=None,
        frame_count=None,
        duration_s=12.5,
        bit_depth=None,
    )
    assert MediaInfo.from_json(info.to_json()) == info


def test_enum_values_match_spec():
    assert [c.value for c in Category] == ["twarze", "tekst", "glos"]
    assert [c.value for c in TrackCategory] == ["twarz", "tablica", "tekst", "recznie"]
    assert [c.value for c in TrackSource] == ["auto", "redaktor"]
    assert [c.value for c in VideoCodec] == ["h264", "h265", "brak"]
    assert [c.value for c in AudioCodec] == ["aac", "mp3"]
    assert [c.value for c in Container] == ["mp4", "mov", "mp3"]
    assert [c.value for c in Language] == ["pl", "en", "auto"]


def test_null_analyzers_return_nothing():
    video, audio = NullVideoAnalyzer(), NullAudioAnalyzer()
    video.begin(_info(), _config())
    video.process(0, np.zeros((4, 4, 3), np.uint8))
    assert video.finish() == []
    assert video.frames_seen == 1
    assert audio.analyze(None, _info(), _config(), lambda _: None) == []
    assert audio.calls == 1


def test_job_config_reporters_default_empty():
    assert _config().reporters == ()


def test_speech_segment_language_default_none():
    assert SpeechSegment("s", False, 0, 10).language is None


def test_word_probability_default_none():
    assert Word("ala", 0, 10).probability is None
