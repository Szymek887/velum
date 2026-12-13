import io
from dataclasses import replace
from fractions import Fraction
from pathlib import Path

import numpy as np
import pytest

from velum_engine.analyzers import NullAudioAnalyzer
from velum_engine.contract import (
    AudioRedaction,
    Box,
    Category,
    Container,
    JobConfig,
    Language,
    MaskStyle,
    MediaInfo,
    ReporterProfile,
    TrackCategory,
    VideoCodec,
)
from velum_engine.media import probe
from velum_engine.pipeline import analyze
from velum_engine.testing import make_media
from velum_engine.vision.analyzer import VisionAnalyzer
from velum_engine.vision.geometry import Detection
from velum_engine.vision.settings import VisionSettings
from velum_engine.vision.text import TextLine

W, H = 64, 48
SETTINGS = VisionSettings(models_dir=Path("brak"))


def _unit(v) -> np.ndarray:
    v = np.asarray(v, np.float32)
    return v / np.linalg.norm(v)


BASE = _unit(np.arange(1, 513))
_E = np.r_[np.zeros(511), 1.0].astype(np.float32)
OTHER = _unit(_E - (_E @ BASE) * BASE)  # prostopadły do BASE


class Fake:
    def __init__(self, result):
        self.result = result
        self.calls = 0
        self.shapes = []

    def detect(self, bgr):
        self.calls += 1
        self.shapes.append(bgr.shape)
        return self.result(self.calls) if callable(self.result) else self.result


class Factories:
    def __init__(self, faces=(), plates=(), text=()):
        self.made: list[str] = []
        self.face = Fake(list(faces))
        self.plate = Fake(list(plates))
        self.ocr = Fake(list(text))
        self.embeddings: list[bool] = []

    def faces(self, embeddings):
        self.made.append("faces")
        self.embeddings.append(embeddings)
        return self.face

    def plates(self):
        self.made.append("plates")
        return self.plate

    def text(self):
        self.made.append("text")
        return self.ocr

    def analyzer(self, settings=SETTINGS) -> VisionAnalyzer:
        return VisionAnalyzer(settings, faces=self.faces, plates=self.plates, text=self.text)


def _info(rotation: int = 0, frames: int = 5) -> MediaInfo:
    return MediaInfo(
        container=Container.MP4,
        video_codec=VideoCodec.H264,
        audio_codec=None,
        width=W,
        height=H,
        rotation=rotation,
        fps=Fraction(25),
        frame_count=frames,
        duration_s=frames / 25,
        bit_depth=8,
    )


def _config(*categories: Category, **kw) -> JobConfig:
    return JobConfig(
        categories=frozenset(categories or Category),
        text_strict_mode=kw.get("strict", False),
        language=Language.PL,
        reporter_ids=(),
        mask_style=MaskStyle.WYPELNIENIE,
        audio_redaction=AudioRedaction.BIP,
        reporters=kw.get("reporters", ()),
    )


def _run(analyzer, info, config, frames: int = 5):
    analyzer.begin(info, config)
    shape = (info.height, info.width, 3)
    for i in range(frames):
        analyzer.process(i, np.zeros(shape, np.uint8))
    return analyzer.finish()


def _word(text, x0) -> Detection:
    return Detection(x0, 10, x0 + 10, 20, 0.9, text)


LINE = TextLine([_word("Apteka", 0), _word("Jan", 20), _word("Kowalski", 40)])


def test_disabled_category_not_analyzed():
    f = Factories()
    _run(f.analyzer(), _info(), _config(Category.TEKST))
    assert "faces" not in f.made and f.face.calls == 0

    f = Factories()
    _run(f.analyzer(), _info(), _config(Category.TWARZE))
    assert "plates" not in f.made and "text" not in f.made


def test_plates_masked_whenever_text_enabled():
    plain = TextLine([_word("Apteka", 0)])
    f = Factories(plates=[Detection(10, 30, 40, 40, 0.6)], text=[plain])

    tracks = _run(f.analyzer(), _info(), _config(Category.TEKST))

    assert [t.category for t in tracks] == [TrackCategory.TABLICA]
    assert tracks[0].enabled and len(tracks[0].boxes) == 5


def test_only_pii_words_masked():
    f = Factories(text=[LINE])

    tracks = _run(f.analyzer(), _info(), _config(Category.TEKST))

    xs = sorted(t.boxes[0].x for t in tracks)
    assert xs == [20, 40]
    assert all(t.category == TrackCategory.TEKST for t in tracks)


def test_overlapping_pii_words_all_masked():
    numbers = TextLine(
        [_word(t, 12 * i) for i, t in enumerate(["tel.", "600", "700", "800", "900"])]
    )
    f = Factories(text=[numbers])

    tracks = _run(f.analyzer(), _info(), _config(Category.TEKST))

    assert {t.boxes[0].x for t in tracks} == {12, 24, 36, 48}


def test_strict_mode_masks_all_text():
    f = Factories(text=[LINE])

    tracks = _run(f.analyzer(), _info(), _config(Category.TEKST, strict=True))

    assert sorted(t.boxes[0].x for t in tracks) == [0, 20, 40]


def test_reporter_track_left_unmasked():
    f = Factories(faces=[Detection(5, 5, 25, 30, 0.9, BASE)])
    config = _config(Category.TWARZE, reporters=(ReporterProfile(1, BASE[None, :]),))

    (track,) = _run(f.analyzer(), _info(), config)

    assert track.category == TrackCategory.TWARZ
    assert (track.is_reporter, track.enabled, track.needs_review) == (True, False, False)
    assert f.embeddings == [True]


def test_uncertain_reporter_masked_for_review():
    sample = _unit(0.40 * BASE + np.sqrt(1 - 0.16) * OTHER)
    f = Factories(faces=[Detection(5, 5, 25, 30, 0.9, sample)])
    config = _config(Category.TWARZE, reporters=(ReporterProfile(1, BASE[None, :]),))

    (track,) = _run(f.analyzer(), _info(), config)

    assert float(sample @ BASE) == pytest.approx(0.40, abs=1e-4)
    assert (track.is_reporter, track.enabled, track.needs_review) == (False, True, True)


def test_faces_without_reporters_skip_embeddings():
    f = Factories(faces=[Detection(5, 5, 25, 30, 0.9)])

    (track,) = _run(f.analyzer(), _info(), _config(Category.TWARZE))

    assert f.embeddings == [False]
    assert (track.is_reporter, track.enabled, track.confidence) == (False, True, 0.9)


def test_rotated_frame_boxes_in_stored_coordinates():
    f = Factories(faces=[Detection(5, 7, 17, 13, 0.9)])

    (track,) = _run(f.analyzer(), _info(rotation=90), _config(Category.TWARZE))

    assert f.face.shapes[0] == (W, H, 3)  # klatka w pionie
    assert track.boxes[0] == Box(0, 51, 5, 6, 12)


def test_stride_skips_frames():
    f = Factories(faces=[Detection(5, 5, 25, 30, 0.9)])

    (track,) = _run(f.analyzer(replace(SETTINGS, stride=3)), _info(frames=9), _config(), frames=9)

    assert f.face.calls == 3
    assert [b.frame for b in track.boxes] == list(range(9))


def test_analyzer_reusable_between_jobs():
    f = Factories(faces=[Detection(5, 5, 25, 30, 0.9)])
    analyzer = f.analyzer()
    _run(analyzer, _info(), _config(Category.TWARZE))

    tracks = _run(analyzer, _info(), _config(Category.TWARZE))

    assert len(tracks) == 1 and len(tracks[0].boxes) == 5
    assert f.made.count("faces") == 1


def test_analysis_through_pipeline():
    buf = io.BytesIO()
    make_media(buf, width=1280, height=720, frames=10, audio=None)
    info = probe(buf)
    f = Factories(faces=[Detection(100, 100, 200, 220, 0.9)])
    seen: list[float] = []

    result = analyze(
        buf,
        info,
        _config(),
        video=f.analyzer(),
        audio=NullAudioAnalyzer(),
        progress=seen.append,
    )

    faces = [t for t in result.tracks if t.category == TrackCategory.TWARZ]
    assert len(faces) == 1 and len(faces[0].boxes) == 10
    assert seen == sorted(seen) and seen[-1] == 1.0 and len(set(seen)) > 3


def _faces_over_time(people: dict[range, np.ndarray]):
    """Atrapa detektora twarzy: w klatkach z zakresu ``range`` twarz o wektorze ``vector``."""

    def result(call: int):
        frame = call - 1
        for frames, vector in people.items():
            if frame in frames:
                return [Detection(5, 5, 25, 30, 0.9, vector)]
        return []

    return result


def _masked_frames(tracks) -> set[int]:
    return {b.frame for t in tracks if t.enabled for b in t.boxes}


def test_stranger_after_reporter_masked():
    # Osoba postronna w miejscu reportera po krótkiej przerwie nie dziedziczy jego wyniku.
    f = Factories()
    f.face.result = _faces_over_time({range(0, 20): BASE, range(25, 40): OTHER})
    config = _config(Category.TWARZE, reporters=(ReporterProfile(1, BASE[None, :]),))

    tracks = _run(f.analyzer(), _info(frames=40), config, frames=40)

    assert _masked_frames(tracks) >= set(range(20, 40))
    assert not _masked_frames(tracks) & set(range(20))


def test_gap_between_reporter_segments_stays_unmasked():
    f = Factories()
    f.face.result = _faces_over_time({range(0, 20): BASE, range(25, 40): BASE})
    config = _config(Category.TWARZE, reporters=(ReporterProfile(1, BASE[None, :]),))

    tracks = _run(f.analyzer(), _info(frames=40), config, frames=40)

    assert not _masked_frames(tracks)
    assert {b.frame for t in tracks for b in t.boxes} == set(range(40))


def _text_boxes(tracks) -> set[tuple[int, int, int]]:
    return {
        (b.frame, b.x, b.y)
        for t in tracks
        if t.category == TrackCategory.TEKST and t.enabled
        for b in t.boxes
    }


def test_word_read_correctly_only_sometimes_masked_whole_time():
    # Numer widać przez 60 klatek, ale OCR odczytuje go poprawnie tylko w klatkach 30-34
    # (w pozostałych myli cyfrę i suma kontrolna się nie zgadza). To nadal to samo słowo
    # w tym samym miejscu, więc maska obejmuje cały czas jego widoczności.
    def ocr(call: int):
        frame = call - 1
        number = "44051401359" if 30 <= frame < 35 else "44051401358"
        return [TextLine([_word("PESEL", 0), _word(number, 20)])]

    f = Factories()
    f.ocr.result = ocr

    tracks = _run(f.analyzer(), _info(frames=60), _config(Category.TEKST), frames=60)

    assert {(frame, x) for frame, x, _ in _text_boxes(tracks)} == {(i, 20) for i in range(60)}


def test_number_wrapped_to_next_line_masked():
    first = TextLine([_word("tel.", 0), _word("601", 20)])
    second = TextLine([Detection(0, 30, 10, 40, 0.9, "234"), Detection(20, 30, 30, 40, 0.9, "567")])
    f = Factories(text=[first, second])

    tracks = _run(f.analyzer(), _info(), _config(Category.TEKST))

    assert {(x, y) for _, x, y in _text_boxes(tracks)} == {(20, 10), (0, 30), (20, 30)}


def test_vision_finish_clears_config():
    from velum_engine import pii

    f = Factories(faces=[Detection(5, 5, 25, 30, 0.9)], text=[LINE])
    analyzer = f.analyzer()
    config = _config(reporters=(ReporterProfile(1, BASE[None, :]),))

    _run(analyzer, _info(), config)

    assert analyzer.config is None
    assert pii._candidates.cache_info().currsize == 0


def test_words_from_separate_signs_not_joined_into_name():
    # Dwa szyldy daleko od siebie: sklejone dawały „Mood Philly Joe's” jako nazwisko.
    left = TextLine([Detection(0, 10, 40, 30, 0.9, "Mood")])
    right = TextLine([Detection(600, 300, 640, 320, 0.9, "Apteka")])
    f = Factories(text=[left, right])

    tracks = _run(f.analyzer(), _info(), _config(Category.TEKST))

    assert not _text_boxes(tracks)


def test_name_in_subtitle_does_not_mask_later_subtitle_words():
    # Napis dialogowy zmienia się w tym samym miejscu: tylko klatki z nazwiskiem są maskowane.
    def ocr(call: int):
        frame = call - 1
        if frame < 20:
            return [TextLine([_word("Jan", 0), _word("Kowalski", 20)])]
        return [TextLine([_word("ale", 0), _word("dzisiaj", 20)])]

    f = Factories()
    f.ocr.result = ocr

    tracks = _run(f.analyzer(), _info(frames=60), _config(Category.TEKST), frames=60)

    assert {frame for frame, _, _ in _text_boxes(tracks)} == set(range(20))
