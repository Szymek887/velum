from pathlib import Path

import numpy as np
import pytest

from velum_engine.audio.redaction import MAX_TAIL_MS, extend_word_ends, mark_pii, redacted_spans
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

    # Część numeru po słowie „pesel” jest wycinana, ale nie łączy się z drugim mówcą.
    assert _redacted(first) == ["440514"] and _redacted(second) == []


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


def _tone(start_ms, end_ms, total_ms=3000, rate=16_000):
    x = np.zeros(total_ms * rate // 1000, np.float32)
    t = np.arange((end_ms - start_ms) * rate // 1000) / rate
    x[start_ms * rate // 1000 : end_ms * rate // 1000] = 0.3 * np.sin(2 * np.pi * 200 * t)
    return x


def test_redacted_word_end_extends_over_trailing_speech_energy():
    # Whisper skraca koniec ostatniego słowa (np. „-ście” liczebnika): wycięcie sięga do końca
    # energii mowy, ale nie dalej niż limit.
    word = Word("15", 1000, 1200, is_pii=True, redacted=True)
    segment = SpeechSegment("S2", False, 900, 2000, [word, Word("w", 1550, 1700)])

    extend_word_ends([segment], _tone(1000, 1500), SETTINGS)

    assert 1480 <= word.end_ms <= 1510


def test_word_end_extension_is_limited():
    # Czasy słów Whispera przylegają do siebie, więc następne słowo nie jest granicą.
    word = Word("a", 1000, 1100, redacted=True)
    segment = SpeechSegment("S2", False, 900, 2900, [word, Word("b", 1100, 1400)])

    extend_word_ends([segment], _tone(1000, 2800), SETTINGS)

    assert word.end_ms == 1100 + MAX_TAIL_MS


def test_word_end_extension_skips_unredacted_and_silence():
    plain = Word("a", 1000, 1200)
    silent = Word("b", 2000, 2100, redacted=True)
    segment = SpeechSegment("S2", False, 900, 2500, [plain, silent])

    extend_word_ends([segment], _tone(1000, 1500), SETTINGS)

    assert (plain.end_ms, silent.end_ms) == (1200, 2100)


def test_word_end_extension_does_not_enter_other_speakers_speech():
    word = Word("a", 1000, 1100, redacted=True)
    guest = SpeechSegment("S2", False, 900, 1200, [word])
    reporter = SpeechSegment("S1", True, 1250, 2000, [Word("ok", 1260, 1900)])

    extend_word_ends([guest, reporter], _tone(1000, 2000), SETTINGS)

    assert word.end_ms == 1250


def test_word_end_extension_bridges_short_gap_but_not_long_one():
    x = _tone(1000, 1300) + _tone(1380, 1600)  # przerwa 80 ms
    word = Word("a", 1000, 1200, redacted=True)
    extend_word_ends([SpeechSegment("S2", False, 900, 2000, [word])], x, SETTINGS)
    assert 1590 <= word.end_ms <= 1610

    y = _tone(1000, 1300) + _tone(1500, 1800)  # przerwa 200 ms
    word = Word("a", 1000, 1200, redacted=True)
    extend_word_ends([SpeechSegment("S2", False, 900, 2000, [word])], y, SETTINGS)
    assert 1290 <= word.end_ms <= 1310


def test_bystander_segment_without_words_is_cut_whole():
    # Whisper nie odczytał żadnego słowa: treść jest nieznana, więc cała wypowiedź osoby
    # postronnej jest wycinana jak słowo niezrozumiałe (zasada ostrożności).
    reporter = SpeechSegment("S1", True, 0, 1000, [])
    bystander = SpeechSegment("S2", False, 1000, 2500, [])
    unknown = SpeechSegment("nieznany", False, 4000, 4300, [])

    assert redacted_spans([reporter, bystander, unknown], 40) == [(1000, 2500), (4000, 4300)]


def test_reporter_segment_without_words_is_not_cut():
    assert redacted_spans([SpeechSegment("S1", True, 0, 1000, [])], 40) == []


# Numery podyktowane z błędem rozpoznania (zła cyfra, zgubiona grupa) albo rozbite na grupy:
# w mowie wycinane bez sprawdzania sumy kontrolnej (zasada ostrożności, NF-05).
@pytest.mark.parametrize(
    ("text", "expected", "kind"),
    [
        ("mój PESEL to 85031204410", ["85031204410"], "pesel"),
        ("PESEL 850312 04417", ["850312", "04417"], "pesel"),
        ("PESEL 850 312 044 17", ["850", "312", "044", "17"], "pesel"),
        ("mój PESEL to 85031204418", ["85031204418"], "pesel"),
        ("mój PESEL to 8 5 0 3 1 2 0 4 4 1 8", list("85031204418"), "pesel"),
        ("numer telefonu 604 123 45", ["604", "123", "45"], "telefon"),
        (
            "mój numer to sześćset cztery sto dwadzieścia trzy czterysta pięćdziesiąt sześć",
            "sześćset cztery sto dwadzieścia trzy czterysta pięćdziesiąt sześć".split(),
            None,
        ),
    ],
)
def test_dictated_numbers_cut_without_checksum(text, expected, kind):
    segment = _segment(text, probs=[0.9] * len(text.split()))

    mark_pii([segment], SETTINGS)

    assert _redacted(segment) == expected
    if kind is not None:
        assert {w.pii_type for w in segment.words if w.redacted} == {kind}


def test_tail_group_after_filler_is_cut_after_keyword():
    segment = _segment("PESEL 850 312 044 eee 17 dziękuję")

    mark_pii([segment], SETTINGS)

    assert _redacted(segment) == ["850", "312", "044", "eee", "17"]


def test_short_partial_number_after_keyword_is_cut():
    segment = _segment("telefon 604 12 dziękuję")

    mark_pii([segment], SETTINGS)

    assert _redacted(segment) == ["604", "12"]


@pytest.mark.parametrize(
    "text",
    [
        "mam 3 dzieci i 2 psy",
        "w 2024 roku przyszło 300 osób",
        "kosztowało sto tysięcy złotych",
        "to jest numer 1 na liście",
    ],
)
def test_ordinary_numbers_are_kept(text):
    segment = _segment(text)

    mark_pii([segment], SETTINGS)

    assert _redacted(segment) == []


def test_text_in_frame_still_requires_checksum():
    # Reguła bez sumy kontrolnej dotyczy tylko mowy; tekst z kadru (M4) bez zmian.
    from velum_engine.pii import find_pii

    assert find_pii(["PESEL", "85031204418"], Language.PL) == []
