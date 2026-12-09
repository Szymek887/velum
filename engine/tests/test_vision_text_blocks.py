from velum_engine.vision.geometry import Detection
from velum_engine.vision.text import TextLine, blocks


def _line(x0: float, y0: float, x1: float, y1: float, text: str = "słowo") -> TextLine:
    return TextLine([Detection(x0, y0, x1, y1, 0.9, text)])


def _texts(groups) -> list[list[str]]:
    return sorted([w.payload for line in g for w in line.words] for g in groups)


def test_two_line_subtitle_is_one_block_in_reading_order():
    second = _line(500, 950, 1400, 1000, "Kallas,")
    first = _line(550, 890, 1350, 940, "Kaja")
    assert _texts(blocks([second, first])) == [["Kaja", "Kallas,"]]


def test_distant_signs_are_separate_blocks():
    assert len(blocks([_line(0, 10, 40, 30), _line(600, 300, 640, 320)])) == 2


def test_lines_without_horizontal_overlap_are_separate():
    assert len(blocks([_line(0, 10, 40, 30), _line(100, 35, 140, 55)])) == 2


def test_different_font_sizes_are_separate():
    # Plakat z nazwiskami tuż nad napisem dialogowym.
    poster = _line(650, 775, 730, 830)
    subtitle = _line(640, 845, 1240, 930)
    assert len(blocks([poster, subtitle])) == 2


def test_chain_of_lines_joins_transitively():
    lines = [_line(0, y, 100, y + 20) for y in (0, 30, 60)]
    assert len(blocks(lines)) == 1
