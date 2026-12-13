import io
import random
from dataclasses import replace
from fractions import Fraction

import pytest

from velum_engine.contract import AudioCodec, Container, VideoCodec
from velum_engine.media import MediaRejected, probe, validate
from velum_engine.testing import make_media


def _media(**kwargs) -> io.BytesIO:
    buf = io.BytesIO()
    make_media(buf, **kwargs)
    buf.seek(0)
    return buf


def _rejected(src: io.BytesIO) -> MediaRejected:
    with pytest.raises(MediaRejected) as excinfo:
        validate(probe(src))
    return excinfo.value


def test_probe_mp4_h264_aac():
    info = probe(_media())
    assert info.container == Container.MP4
    assert info.video_codec == VideoCodec.H264
    assert info.audio_codec == AudioCodec.AAC
    assert (info.width, info.height) == (1280, 720)
    assert info.fps == 25
    assert info.frame_count == 25
    assert info.bit_depth == 8
    validate(info)


def test_probe_rewinds_source():
    src = _media()
    probe(src)
    assert src.tell() == 0


def test_probe_mov_h265_4k():
    info = probe(_media(fmt="mov", video="libx265", width=3840, height=2160, frames=12))
    assert info.container == Container.MOV
    assert info.video_codec == VideoCodec.H265
    assert (info.width, info.height) == (3840, 2160)
    validate(info)


def test_probe_mp3_with_cover_art():
    info = probe(_media(fmt="mp3", video=None, audio="libmp3lame", attached_pic=True))
    assert info.container == Container.MP3
    assert info.video_codec == VideoCodec.BRAK
    assert info.audio_codec == AudioCodec.MP3
    assert info.width is None
    validate(info)


def test_probe_reads_rotation():
    info = probe(_media(rotation=90))
    assert info.rotation == 90
    assert (info.width, info.height) == (1280, 720)


def test_probe_portrait_phone_video_is_valid():
    validate(probe(_media(width=720, height=1280)))


def test_avi_rejected():
    error = _rejected(_media(fmt="avi", video="mpeg4", audio=None))
    assert error.code == "format"
    assert "MP4, MOV, MP3" in error.message


def test_480p_rejected():
    error = _rejected(_media(width=854, height=480))
    assert error.code == "resolution"
    assert "854×480" in error.message


def test_31_minute_file_rejected():
    info = probe(_media())
    with pytest.raises(MediaRejected) as excinfo:
        validate(replace(info, duration_s=1860.0))
    assert excinfo.value.code == "duration"
    assert "31:00" in excinfo.value.message
    validate(replace(info, duration_s=1800.4))


def test_second_audio_stream_rejected():
    with pytest.raises(MediaRejected) as excinfo:
        probe(_media(audio_streams=2))
    assert excinfo.value.code == "streams"


def test_mp4_without_video_rejected():
    with pytest.raises(MediaRejected) as excinfo:
        probe(_media(video=None))
    assert excinfo.value.code == "no_video"


def test_garbage_rejected_as_unreadable():
    # Stałe bajty zamiast os.urandom: losowy szum bywa rozpoznawany przez FFmpeg jako format
    # (np. h263, ok. 1 na 300 prób) i test migał.
    garbage = random.Random(0).randbytes(1024 * 1024)
    with pytest.raises(MediaRejected) as excinfo:
        probe(io.BytesIO(garbage))
    assert excinfo.value.code == "unreadable"
    whole = _media(frames=50).getvalue()
    with pytest.raises(MediaRejected) as excinfo:
        probe(io.BytesIO(whole[: len(whole) // 2]))
    assert excinfo.value.code == "unreadable"


def test_unexpected_read_error_rejected_as_unreadable(monkeypatch):
    from velum_engine import media

    def broken(fmt):
        raise ValueError("nieoczekiwana wartość w pliku")

    monkeypatch.setattr(media, "_inspect", broken)
    with pytest.raises(MediaRejected) as excinfo:
        probe(_media())
    assert excinfo.value.code == "unreadable"


def test_invalid_utf8_metadata_is_accepted():
    # Tytuł zapisany w innym kodowaniu (np. Windows-1250) nie może odrzucić materiału.
    data = _media(metadata={"title": "Kowalski"}).getvalue()
    info = probe(io.BytesIO(data.replace(b"Kowalski", b"Kow\xb3ski\xff")))
    assert info.container == Container.MP4


def test_odd_resolution_rejected():
    info = probe(_media())
    with pytest.raises(MediaRejected) as excinfo:
        validate(replace(info, width=1281))
    assert excinfo.value.code == "odd_resolution"
    assert "1281×720" in excinfo.value.message


def test_mpeg4_codec_in_mp4_rejected():
    error = _rejected(_media(video="mpeg4"))
    assert error.code == "video_codec"
    assert "H.264, H.265" in error.message


def test_ntsc_frame_rate_kept_exact():
    info = probe(_media(fps=Fraction(30000, 1001), frames=30))
    assert info.fps == Fraction(30000, 1001)
