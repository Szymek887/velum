import io
from pathlib import Path

import av
import numpy as np
import pytest

from velum_engine.analyzers import NullAudioAnalyzer, NullVideoAnalyzer
from velum_engine.contract import (
    NO_VISUAL,
    AudioRedaction,
    Box,
    Category,
    Container,
    JobConfig,
    Language,
    MaskStyle,
    Track,
    TrackCategory,
    VisualContext,
)
from velum_engine.media import probe
from velum_engine.pipeline import analyze, render
from velum_engine.testing import make_media


def _media(**kwargs) -> io.BytesIO:
    buf = io.BytesIO()
    make_media(buf, **kwargs)
    buf.seek(0)
    return buf


def _config(*categories: Category) -> JobConfig:
    return JobConfig(
        categories=frozenset(categories or Category),
        text_strict_mode=False,
        language=Language.AUTO,
        reporter_ids=(),
        mask_style=MaskStyle.WYPELNIENIE,
        audio_redaction=AudioRedaction.BIP,
    )


def _analyze(src, config):
    video, audio = NullVideoAnalyzer(), NullAudioAnalyzer()
    values: list[float] = []
    result = analyze(src, probe(src), config, video=video, audio=audio, progress=values.append)
    return result, video, audio, values


def _render(src, tmp_path: Path, tracks=(), style=MaskStyle.WYPELNIENIE) -> Path:
    info = probe(src)
    dst = tmp_path / f"wynik.{info.container.value}"
    render(src, info, list(tracks), style, dst, preset="ultrafast", progress=lambda _: None)
    return dst


def _luma(path: Path) -> list[np.ndarray]:
    with av.open(str(path)) as c:
        return [f.to_ndarray(format="gray") for f in c.decode(c.streams.video[0])]


def _white(width=1280, height=720):
    return lambda i: np.full((height, width, 3), 255, np.uint8)


def test_only_voice_category_skips_video_analysis():
    result, video, audio, _ = _analyze(_media(), _config(Category.GLOS))
    assert video.frames_seen == 0
    assert audio.calls == 1
    assert result.tracks == [] and result.segments == []


def test_video_categories_feed_every_frame():
    _, video, audio, _ = _analyze(_media(), _config(Category.TWARZE))
    assert video.frames_seen == 25
    assert audio.calls == 0


def test_mp3_never_decodes_video():
    src = _media(fmt="mp3", video=None, audio="libmp3lame", attached_pic=True)
    _, video, audio, _ = _analyze(src, _config())
    assert video.frames_seen == 0
    assert audio.calls == 1


class _OneTrackVideo(NullVideoAnalyzer):
    def finish(self) -> list[Track]:
        return [Track(TrackCategory.TWARZ, [Box(0, 1, 2, 3, 4)], 0.9)]


class _RecordingAudio(NullAudioAnalyzer):
    def analyze(self, source, info, config, progress, visual=NO_VISUAL):
        self.visual = visual
        return super().analyze(source, info, config, progress, visual)


def _analyze_with(src, config, video):
    audio = _RecordingAudio()
    result = analyze(src, probe(src), config, video=video, audio=audio, progress=lambda _: None)
    return result, audio.visual


def test_audio_analyzer_gets_tracks_and_frame_times():
    result, visual = _analyze_with(_media(), _config(), _OneTrackVideo())
    assert len(visual.frame_ms) == 25
    assert visual.frame_ms[1] - visual.frame_ms[0] == 40
    assert visual.tracks == (result.tracks[0],)
    assert visual.tracks[0] is result.tracks[0]


def test_audio_analyzer_gets_empty_context_for_mp3():
    src = _media(fmt="mp3", video=None, audio="libmp3lame", attached_pic=True)
    _, visual = _analyze_with(src, _config(), _OneTrackVideo())
    assert visual == VisualContext()


def test_frame_times_follow_variable_fps():
    _, visual = _analyze_with(_media(pts=[0, 40, 120, 130]), _config(), _OneTrackVideo())
    assert visual.frame_ms == (0, 40, 120, 130)


def test_progress_is_monotonic_and_ends_at_one():
    _, _, _, values = _analyze(_media(), _config())
    assert values == sorted(values)
    assert all(0 <= v <= 1 for v in values)
    assert values[-1] == 1.0


def test_progress_does_not_go_back_when_audio_analysis_starts():
    class ReportingAudio(NullAudioAnalyzer):
        def analyze(self, source, info, config, progress, visual=NO_VISUAL):
            for value in (0.0, 0.5, 1.0):
                progress(value)
            return super().analyze(source, info, config, progress, visual)

    src = _media(frames=25)
    values: list[float] = []
    analyze(
        src,
        probe(src),
        _config(),
        video=NullVideoAnalyzer(),
        audio=ReportingAudio(),
        progress=values.append,
    )

    assert values == sorted(values)
    assert values[-1] == 1.0
    # Obraz zajmuje pierwszą połowę skali, mowa drugą; 1.0 tylko po zakończeniu całości.
    assert max(v for v in values if v < 1.0) == 0.99
    assert 0.5 in values and 0.75 in values


def test_render_keeps_container_codecs_resolution_and_frame_count(tmp_path):
    src = _media(fmt="mov", video="libx265", width=3840, height=2160, frames=12)
    before = probe(src)
    after = probe(open(_render(src, tmp_path), "rb"))
    assert after.container == Container.MOV
    for field in ("video_codec", "audio_codec", "width", "height", "frame_count"):
        assert getattr(after, field) == getattr(before, field), field


def test_render_keeps_timestamps_of_variable_frame_rate_video(tmp_path):
    pts = [0, 40, 1000, 1040, 3000, 3500, 3540]

    def times(path_or_buf):
        with av.open(path_or_buf) as c:
            v = c.streams.video[0]
            return [float(f.pts * f.time_base) for f in c.decode(v)]

    src = _media(pts=pts)
    expected = times(src)
    src.seek(0)
    assert times(str(_render(src, tmp_path))) == pytest.approx(expected)


def test_render_copies_audio_packets_unchanged(tmp_path):
    def packets(path_or_buf):
        with av.open(path_or_buf) as c:
            return [bytes(p) for p in c.demux(c.streams.audio[0]) if p.size]

    src = _media()
    expected = packets(src)
    src.seek(0)
    assert packets(str(_render(src, tmp_path))) == expected


def test_render_masks_track_area(tmp_path):
    src = _media(pattern=_white())
    track = Track(
        category=TrackCategory.TWARZ,
        boxes=[Box(i, 400, 200, 200, 200) for i in range(5)],
        confidence=0.9,
    )
    frames = _luma(_render(src, tmp_path, [track]))
    for i in range(5):
        assert frames[i][200:400, 400:600].mean() < 30
        assert frames[i][500:700, 900:1200].mean() > 200
    assert frames[5][200:400, 400:600].mean() > 200


def test_pixelation_style_renders(tmp_path):
    src = _media(frames=3)
    track = Track(TrackCategory.TWARZ, [Box(0, 400, 200, 200, 200)], 0.9)
    assert _render(src, tmp_path, [track], MaskStyle.PIKSELIZACJA).exists()


def test_disabled_track_is_not_masked(tmp_path):
    src = _media(pattern=_white(), frames=3)
    track = Track(TrackCategory.TWARZ, [Box(0, 400, 200, 200, 200)], 0.9, enabled=False)
    assert _luma(_render(src, tmp_path, [track]))[0][200:400, 400:600].mean() > 200


def test_render_strips_metadata_and_side_streams(tmp_path):
    meta = {"title": "Jan Kowalski", "location": "+50.06+019.94/"}
    with av.open(str(_render(_media(metadata=meta), tmp_path))) as c:
        assert "title" not in c.metadata and "location" not in c.metadata
    src = _media(fmt="mp3", video=None, audio="libmp3lame", attached_pic=True, metadata=meta)
    with av.open(str(_render(src, tmp_path))) as c:
        assert len(c.streams.video) == 0
        assert "title" not in c.metadata


def test_render_keeps_rotation(tmp_path):
    assert probe(open(_render(_media(rotation=90, frames=3), tmp_path), "rb")).rotation == 90


def test_render_keeps_10_bit_hevc(tmp_path):
    src = _media(video="libx265", pix_fmt="yuv420p10le", frames=3)
    assert probe(src).bit_depth == 10
    assert probe(open(_render(src, tmp_path), "rb")).bit_depth == 10


def _colour(path) -> tuple[int, int, int, int]:
    with av.open(str(path)) as c:
        cc = c.streams.video[0].codec_context
        return cc.color_primaries, cc.color_trc, cc.colorspace, cc.color_range


def _tagged_source(encoder: str, pix_fmt: str, fmt: str, tags: dict[str, int], options=None):
    buf = io.BytesIO()
    with av.open(buf, "w", format=fmt) as out:
        stream = out.add_stream(encoder, rate=25, options=options or {})
        stream.width, stream.height, stream.pix_fmt = 1280, 720, pix_fmt
        for name, value in tags.items():
            setattr(stream.codec_context, name, value)
        if encoder == "libx265":
            stream.codec_tag = "hvc1"
        for i in range(3):
            frame = av.VideoFrame.from_ndarray(np.zeros((720, 1280, 3), np.uint8), format="rgb24")
            frame = frame.reformat(format=pix_fmt)
            frame.pts = i
            out.mux(stream.encode(frame))
        out.mux(stream.encode())
    buf.seek(0)
    return buf


def test_render_keeps_hdr_colour_tags(tmp_path):
    # iPhone „HDR video”: HEVC 10-bit BT.2020 HLG. Bez znaczników odtwarzacz pokaże
    # wyblakłe kolory.
    tags = {"color_primaries": 9, "color_trc": 18, "colorspace": 9}
    x265 = "log-level=error:colorprim=bt2020:transfer=arib-std-b67:colormatrix=bt2020nc"
    src = _tagged_source("libx265", "yuv420p10le", "mov", tags, {"x265-params": x265})
    assert _colour(_render(src, tmp_path))[:3] == (9, 18, 9)


def test_render_keeps_full_colour_range(tmp_path):
    src = _tagged_source("libx264", "yuv420p", "mp4", {"color_range": 2})
    assert _colour(_render(src, tmp_path))[3] == 2


def test_failed_render_leaves_no_partial_file(tmp_path):
    src = _media(frames=50)
    info = probe(src)
    broken = io.BytesIO(src.getvalue()[:4096] + b"\x00" * 200_000)
    with pytest.raises(av.FFmpegError):
        render(
            broken,
            info,
            [],
            MaskStyle.WYPELNIENIE,
            tmp_path / "wynik.mp4",
            preset="ultrafast",
            progress=lambda _: None,
        )
    assert list(tmp_path.iterdir()) == []
