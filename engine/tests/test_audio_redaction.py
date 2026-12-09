from pathlib import Path

from velum_engine.audio.redaction import mark_pii, redacted_spans
from velum_engine.audio.settings import AudioSettings
from velum_engine.contract import Language, SpeechSegment, Word

SETTINGS = AudioSettings(models_dir=Path("."))


def _segment(text, speaker="S1", reporter=False, start=0, probs=None, language=Language.PL):
    words = [
        Word(w, start + i * 100, start + i * 100 + 90, probability=probs[i] if probs else None)
        for i, w in enumerate(text.split())
    ]
    return SpeechSegment(speaker, reporter, start, words[-1].end_ms, words, language)


def _redacted(segment):
    return [w.text for w in segment.words if w.redacted]


def test_t10_name_address_phone():
    segment = _segment(
        "Nazywam się Anna Nowak, mieszkam na ul. Długiej 5 w Krakowie, mój telefon 604 123 456"
    )

    mark_pii([segment], SETTINGS)

    redacted = _redacted(segment)
    assert {"Anna", "Nowak,", "ul.", "Długiej", "5", "604", "123", "456"} <= set(redacted)
    assert not {"Nazywam", "mieszkam", "telefon"} & set(redacted)
    by_text = {w.text: w for w in segment.words}
    assert by_text["Anna"].pii_type == "imie_nazwisko"
    assert by_text["Długiej"].pii_type == "adres"
    assert by_text["604"].pii_type == "telefon"
    assert all(w.is_pii for w in segment.words if w.redacted)


def test_number_split_across_segments():
    first = _segment("mój pesel to 440514", start=0)
    second = _segment("01359 dziękuję", start=1000)

    mark_pii([first, second], SETTINGS)

    assert _redacted(first) == ["440514"]
    assert _redacted(second) == ["01359"]
    assert second.words[0].pii_type == "pesel"


def test_number_in_words_across_segments_marks_absorbed_words():
    first = _segment("numer sześćset", start=0)
    second = _segment("cztery sto dwadzieścia trzy czterysta pięćdziesiąt sześć", start=1000)

    mark_pii([first, second], SETTINGS)

    assert _redacted(first) == ["sześćset"]
    assert len(_redacted(second)) == len(second.words)


def test_different_speakers_are_not_joined():
    first = _segment("pesel 440514", speaker="S1", start=0)
    second = _segment("01359", speaker="S2", start=1000)

    mark_pii([first, second], SETTINGS)

    assert _redacted(first) == [] and _redacted(second) == []


def test_reporter_personal_data_is_redacted_too():
    segment = _segment("mój telefon 604 123 456", reporter=True)

    mark_pii([segment], SETTINGS)

    assert _redacted(segment) == ["604", "123", "456"]


def test_redacted_spans_padded_and_merged():
    segment = SpeechSegment(
        "S1",
        False,
        0,
        2000,
        [
            Word("a", 1000, 1200, redacted=True),
            Word("b", 1250, 1400, redacted=True),
            Word("c", 1500, 1600),
        ],
    )

    assert redacted_spans([segment], 40) == [(960, 1440)]


def test_unsure_words_bystander_only():
    bystander = _segment("to jest chyba tak", speaker="S2", probs=[0.9, 0.1, 0.9, 0.9])
    reporter = _segment(
        "to jest chyba tak", speaker="S1", reporter=True, probs=[0.9, 0.1, 0.9, 0.9]
    )

    mark_pii([bystander, reporter], SETTINGS)

    assert _redacted(bystander) == ["jest"]
    assert bystander.words[1].pii_type == "niezrozumiale"
    assert bystander.words[1].is_pii
    assert _redacted(reporter) == []


def test_unsure_word_keeps_personal_data_type():
    segment = _segment("telefon 604 123 456", speaker="S2", probs=[0.9, 0.1, 0.9, 0.9])

    mark_pii([segment], SETTINGS)

    assert segment.words[1].pii_type == "telefon"


def test_unsure_threshold_is_exclusive_and_missing_probability_is_sure():
    segment = _segment("a b c", speaker="S2", probs=[0.30, 0.29, None])

    mark_pii([segment], SETTINGS)

    assert _redacted(segment) == ["b"]


def test_redacted_spans_stay_within_their_segment():
    reporter = SpeechSegment("S1", True, 0, 1000, [Word("ok", 900, 1000)])
    bystander = SpeechSegment(
        "S2",
        False,
        1000,
        2000,
        [Word("a", 1010, 1200, redacted=True), Word("b", 1900, 1990, redacted=True)],
    )

    assert redacted_spans([reporter, bystander], 40) == [(1000, 1240), (1860, 2030)]


def test_unsure_word_of_unknown_speaker_is_redacted():
    segment = _segment("to jest", speaker="nieznany", probs=[0.9, 0.1])

    mark_pii([segment], SETTINGS)

    assert _redacted(segment) == ["jest"]


def test_redacted_spans_extend_past_own_segment_end():
    # Koniec tury wyznacza VAD, a energia ostatniego słowa bywa dłuższa: dopełnienie wychodzi
    # poza segment, byle nie w mowę kolejnego mówcy.
    first = SpeechSegment("S2", False, 0, 1000, [Word("a", 900, 1000, redacted=True)])
    other = SpeechSegment("S1", True, 1020, 2000, [Word("ok", 1030, 1100)])
    last = SpeechSegment("S2", False, 3000, 4000, [Word("b", 3900, 4000, redacted=True)])

    assert redacted_spans([first, other, last], 40) == [(860, 1020), (3860, 4040)]
