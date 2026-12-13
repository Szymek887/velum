import pytest

from velum_engine.contract import Language
from velum_engine.pii import PiiType, Span, find_pii, pii_words

PL = Language.PL


def _types(words, language=PL):
    return [(s.start, s.end, s.type) for s in find_pii(words, language)]


def test_pesel_with_valid_checksum():
    assert find_pii(["PESEL", "44051401359"], PL) == [Span(1, 2, PiiType.PESEL)]
    assert find_pii(["PESEL", "44051401358"], PL) == []


def test_pesel_split_by_spaces():
    assert _types(["440514", "01359"]) == [(0, 2, PiiType.PESEL)]


@pytest.mark.parametrize(
    ("words", "span"),
    [
        (["tel", "601", "234", "567"], (1, 4)),
        (["tel.", "601-234-567"], (1, 2)),
        (["+48", "601234567"], (0, 2)),
    ],
)
def test_phone_numbers(words, span):
    assert _types(words) == [(*span, PiiType.TELEFON)]


def test_email():
    assert _types(["pisz:", "jan.kowalski@example.pl"]) == [(1, 2, PiiType.EMAIL)]


def test_id_card_checksum():
    assert _types(["dowód", "ABA300000"]) == [(1, 2, PiiType.DOKUMENT)]
    assert _types(["dowód", "ABA300001"]) == []


def test_passport_number():
    assert _types(["paszport", "EA1234567"]) == [(1, 2, PiiType.DOKUMENT)]


def test_iban_checksum():
    iban = ["PL61", "1090", "1014", "0000", "0712", "1981", "2874"]
    assert _types(["konto"] + iban) == [(1, 8, PiiType.KONTO)]
    assert _types(["61109010140000071219812874"]) == [(0, 1, PiiType.KONTO)]
    assert _types(["61109010140000071219812875"]) == []


def test_street_address():
    assert _types(["ul.", "Żółkiewska", "12"]) == [(0, 3, PiiType.ADRES)]
    assert _types(["al.", "Jana", "Pawła", "II", "15/3", "Kraków"]) == [(0, 5, PiiType.ADRES)]


def test_postal_code_with_city():
    assert _types(["30-059", "Kraków"]) == [(0, 2, PiiType.ADRES)]


def test_birth_date():
    assert _types(["ur.", "14.05.1944"]) == [(0, 2, PiiType.DATA_URODZENIA)]
    assert _types(["termin", "14.05.1944"]) == []


def test_person_name_pl():
    assert _types(["Grzegorz", "Brzęczyszczykiewicz"]) == [(0, 2, PiiType.IMIE_NAZWISKO)]


def test_person_name_en():
    assert _types(["Anna", "Nowak"], Language.EN) == [(0, 2, PiiType.IMIE_NAZWISKO)]


def test_auto_language_uses_both_models():
    assert _types(["Anna", "Nowak"], Language.AUTO) == [(0, 2, PiiType.IMIE_NAZWISKO)]


def test_plain_text_has_no_pii():
    assert find_pii(["Apteka", "Zdrowie", "czynne", "8-20"], PL) == []


def test_spans_do_not_overlap():
    spans = find_pii(["Jan", "Kowalski", "PESEL", "44051401359", "tel", "601234567"], PL)
    assert [(s.start, s.end) for s in spans] == [(0, 2), (3, 4), (5, 6)]
    assert [s.type for s in spans] == [PiiType.IMIE_NAZWISKO, PiiType.PESEL, PiiType.TELEFON]


def test_empty_input():
    assert find_pii([], PL) == []


def test_masking_covers_overlapping_candidates():
    # Etykiety nie mogą się nakładać, ale maska obejmuje słowa wszystkich trafień:
    # „900” należy do drugiego dopasowania numeru, które przegrywa z pierwszym.
    words = ["tel.", "600", "700", "800", "900"]
    labelled = {i for s in find_pii(words, PL) for i in range(s.start, s.end)}
    assert pii_words(words, PL) >= labelled | {4}
    assert 0 not in pii_words(["Apteka", "600700800"], PL)


@pytest.mark.parametrize(
    ("words", "span"),
    [
        (["kontakt", "jan.kowalski@", "wp.pl"], (1, 3)),
        (["jan.kowalski", "@", "wp.pl"], (0, 3)),
        (["jan.kowalski", "@wp.", "pl", "dziś"], (0, 3)),
    ],
)
def test_email_split_by_ocr(words, span):
    assert (*span, PiiType.EMAIL) in _types(words)


def test_email_not_glued_to_neighbour_word():
    assert _types(["pisz", "jan@wp.pl"]) == [(1, 2, PiiType.EMAIL)]


@pytest.mark.parametrize(
    ("words", "kind"),
    [
        (["PESEL:44051401359"], PiiType.PESEL),
        (["tel.601234567"], PiiType.TELEFON),
        (["Tel:601-234-567"], PiiType.TELEFON),
        (["Dowód:ABA300000"], PiiType.DOKUMENT),
        (["tel:601", "234", "567"], PiiType.TELEFON),
    ],
)
def test_label_glued_to_number(words, kind):
    assert _types(words) == [(0, len(words), kind)]


def test_label_glued_to_invalid_number_is_not_pii():
    assert _types(["PESEL:44051401358"]) == []


@pytest.mark.parametrize(
    ("words", "span"),
    [
        (["Ul.Marszałkowska", "12"], (0, 2)),
        (["mieszka", "al.Mickiewicza", "5/3", "Kraków"], (1, 3)),
    ],
)
def test_street_prefix_glued_to_name(words, span):
    assert _types(words) == [(*span, PiiType.ADRES)]


@pytest.mark.parametrize(
    ("words", "span", "language"),
    [
        (["ur.", "01.02.1980r."], (0, 2), PL),
        (["data", "urodzenia:", "01.02.1980"], (1, 3), PL),
        (["ur.", "1", "lutego", "1980", "r."], (0, 4), PL),
        (["urodzona", "14", "maja", "1944r."], (0, 4), PL),
        (["born", "1", "February", "1980"], (0, 4), Language.EN),
        (["born", "February", "1,", "1980"], (0, 4), Language.EN),
    ],
)
def test_birth_date_formats(words, span, language):
    assert (*span, PiiType.DATA_URODZENIA) in _types(words, language)


def test_date_in_words_without_birth_keyword_is_not_pii():
    assert _types(["koncert", "1", "lutego", "2027"]) == []


def test_postal_code_written_with_space():
    assert _types(["00", "950", "Warszawa"]) == [(0, 3, PiiType.ADRES)]


def test_phone_with_0048_prefix():
    assert _types(["tel", "0048", "601", "234", "567"]) == [(1, 5, PiiType.TELEFON)]


def test_entity_characters_map_to_words():
    from velum_engine.pii import _WordIndex

    index = _WordIndex(["Pan", "Jan", "Kowalski", "mówi"])  # "Pan Jan Kowalski mówi"
    assert index.text == "Pan Jan Kowalski mówi"
    assert index.words(4, 16) == (1, 3)  # „Jan Kowalski”
    assert index.words(5, 10) == (1, 3)  # fragment słów rozszerza się na całe słowa
    assert index.words(0, 3) == (0, 1)


def test_entity_mapping_is_fast_on_long_transcripts():
    # M5: transkrypcja 30 min to kilka tysięcy słów i setki nazwisk.
    import time

    from velum_engine.pii import _WordIndex

    words = ["słowo"] * 20_000
    index = _WordIndex(words)
    started = time.perf_counter()
    spans = [index.words(i * 6, i * 6 + 5) for i in range(0, 20_000, 2)]
    assert spans[:2] == [(0, 1), (2, 3)]
    assert time.perf_counter() - started < 0.5


def test_words_absorbed_by_spoken_number_do_not_shorten_the_window():
    # Puste słowa (liczba zapisana słowami) nie liczą się do limitu słów numeru.
    words = ["44", "", "0", "5", "14", "", "0", "1", "35", "", "9"]

    assert _types(words) == [(0, 11, PiiType.PESEL)]
    assert pii_words(words, PL) == set(range(11))


def test_spoken_birth_date_with_filler_word():
    assert _types(["urodziłem", "się", "1", "lutego", "1980"]) == [(0, 5, PiiType.DATA_URODZENIA)]
    assert _types(["urodziła", "się", "01.02.1980"]) == [(0, 3, PiiType.DATA_URODZENIA)]


def test_number_dictated_digit_by_digit_is_joined():
    phone = list("604123456")
    pesel = list("44051401359")

    assert _types(["numer"] + phone) == [(1, 10, PiiType.TELEFON)]
    assert _types(["pesel"] + pesel) == [(1, 12, PiiType.PESEL)]


def test_account_number_in_digits_and_in_pairs():
    nrb = "61109010140000071219812874"

    assert _types(["konto"] + list(nrb)) == [(1, 27, PiiType.KONTO)]
    assert _types(["konto"] + [nrb[i : i + 2] for i in range(0, 26, 2)]) == [(1, 14, PiiType.KONTO)]


def test_word_before_dictated_digits_is_not_a_passport_prefix():
    words = ["is"] + list("604123456")

    assert _types(words) == [(1, 10, PiiType.TELEFON)]
    assert pii_words(words, Language.EN) == set(range(1, 10))


def test_birth_date_with_two_word_day_and_absorbed_words():
    words = ["urodziłem", "się", "21", "", "marca", "1991", "", "", "", "roku"]

    assert _types(words) == [(0, 9, PiiType.DATA_URODZENIA)]


def test_clear_cache_empties_memory():
    from velum_engine import pii

    find_pii(["PESEL", "44051401359"], PL)
    assert pii._candidates.cache_info().currsize > 0

    pii.clear_cache()

    assert pii._candidates.cache_info().currsize == 0


@pytest.mark.parametrize("street", ["Ulicę", "ulicy", "ulicą", "Ulice"])
def test_street_word_in_inflected_forms(street):
    # Whisper zapisuje fleksyjnie: „Ulicę Mickiewicza 15”.
    assert _types([street, "Mickiewicza", "15."]) == [(0, 3, PiiType.ADRES)]


def test_person_name_in_capitals():
    # Listy kandydatów i plakaty: imię i nazwisko wersalikami.
    assert _types(["ALLAN", "UNT"], Language.EN) == [(0, 2, PiiType.IMIE_NAZWISKO)]


def test_single_capitalised_word_is_not_a_name():
    # Logo albo szyld wersalikami nie staje się imieniem po zamianie na zapis tytułowy.
    assert _types(["VOA"], Language.EN) == []
