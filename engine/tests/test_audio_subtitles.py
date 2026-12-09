import re

from velum_engine.audio.subtitles import speaker_labels, to_srt, to_text
from velum_engine.contract import SpeechSegment, Word

STAMP = r"(\d\d:\d\d:\d\d,\d\d\d)"
CUE = re.compile(rf"(\d+)\n{STAMP} --> {STAMP}\n(.+?)\n(?:\n|\Z)", re.S)


def _words(text: str, start_ms: int = 0, step_ms: int = 300, redacted=()) -> list[Word]:
    return [
        Word(
            word,
            start_ms + i * step_ms,
            start_ms + (i + 1) * step_ms,
            is_pii=i in redacted,
            pii_type="pesel" if i in redacted else None,
            redacted=i in redacted,
        )
        for i, word in enumerate(text.split())
    ]


def _segment(speaker, text, start_ms=0, *, reporter=False, redacted=(), step_ms=300):
    words = _words(text, start_ms, step_ms, redacted)
    return SpeechSegment(speaker, reporter, start_ms, words[-1].end_ms, words)


def _ms(stamp: str) -> int:
    h, m, rest = stamp.split(":")
    s, ms = rest.split(",")
    return ((int(h) * 60 + int(m)) * 60 + int(s)) * 1000 + int(ms)


def test_srt_marks_redactions():
    # Kolejne wycięte słowa numeru (czytanego grupami) dają jeden znacznik.
    segment = _segment("S1", "mój PESEL to 850 312 044 17 dziękuję", redacted={3, 4, 5, 6})

    srt = to_srt([segment])
    text = to_text([segment])

    assert "mój PESEL to [usunięto] dziękuję" in srt
    assert srt.count("[usunięto]") == 1
    for number in ("850", "312", "044", "17"):
        assert number not in srt and number not in text
    assert "mój PESEL to [usunięto] dziękuję" in text


def test_srt_timing_and_numbering():
    segment = _segment("S1", "dzień dobry państwu", start_ms=1500)

    (cue,) = CUE.findall(to_srt([segment]))

    assert cue[0] == "1"
    assert cue[1] == "00:00:01,500"
    assert cue[2] == "00:00:02,400"


def test_cues_limited_to_two_lines_of_42_chars_and_6_seconds():
    text = " ".join(["słowo"] * 60)
    segment = _segment("S1", text, step_ms=250)

    cues = CUE.findall(to_srt([segment]))

    assert len(cues) > 1
    for _, start, end, body in cues:
        lines = body.split("\n")
        assert len(lines) <= 2
        assert all(len(line) <= 42 for line in lines)
        assert _ms(end) - _ms(start) <= 6000
    spoken = " ".join(" ".join(body.split("\n")) for *_, body in cues)
    assert spoken.count("słowo") == 60


def test_labels_do_not_leak_names():
    segments = [
        _segment("SPEAKER_02", "Jan Kowalski z tej strony", 0),
        _segment("SPEAKER_00", "dzień dobry", 2000, reporter=True),
        _segment("nieznany", "przepraszam", 3000),
        _segment("SPEAKER_02", "jeszcze raz", 4000),
    ]

    labels = speaker_labels(segments)

    assert labels == {"SPEAKER_02": "Mówca 1", "SPEAKER_00": "Reporter", "nieznany": "Mówca 2"}
    srt, text = to_srt(segments), to_text(segments)
    assert "SPEAKER" not in srt + text and "nieznany" not in srt + text
    cue_labels = [body.split(":", 1)[0] for *_, body in CUE.findall(srt)]
    line_labels = [line.split(":", 1)[0] for line in text.splitlines()]
    assert cue_labels == ["Mówca 1", "Reporter", "Mówca 2", "Mówca 1"]
    assert line_labels == cue_labels
    assert "Mówca 1: Jan Kowalski" in text


def test_reporter_segment_without_words_is_skipped():
    empty = SpeechSegment("S1", True, 0, 1000, [])

    assert to_srt([empty]) == ""
    assert to_text([empty]) == ""


def test_bystander_segment_without_words_is_marked_redacted():
    # Render wycina całą niezrozumiałą wypowiedź osoby postronnej, więc napisy to pokazują.
    empty = SpeechSegment("S2", False, 1000, 9000, [])

    assert to_text([empty]) == "Mówca 1: [usunięto]\n"
    cues = CUE.findall(to_srt([empty]))
    assert [(c[1], c[3]) for c in cues] == [("00:00:01,000", "Mówca 1: [usunięto]")]
    assert _ms(cues[0][2]) - _ms(cues[0][1]) <= 6000


def test_long_redaction_run_does_not_exceed_cue_limit():
    # Długi ciąg wyciętych słów (10 s) i pojedyncze słowo dłuższe niż 6 s.
    run = _segment("S1", "a " * 20 + "koniec", step_ms=500, redacted=set(range(20)))
    long_word = SpeechSegment("S2", False, 20_000, 28_000, [Word("eee", 20_000, 28_000)])

    cues = CUE.findall(to_srt([run, long_word]))

    assert [body.split(": ", 1)[1] for *_, body in cues] == ["[usunięto]", "koniec", "eee"]
    for _, start, end, _ in cues:
        assert 0 < _ms(end) - _ms(start) <= 6000
