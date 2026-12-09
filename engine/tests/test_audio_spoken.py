from velum_engine.audio.spoken import normalize
from velum_engine.contract import Language
from velum_engine.pii import PiiType, find_pii, pii_words

PL, EN = Language.PL, Language.EN


def test_polish_phone_in_words():
    words = "mój numer to sześćset cztery sto dwadzieścia trzy czterysta pięćdziesiąt sześć".split()

    result = normalize(words, PL)

    assert len(result) == len(words)
    assert result[:3] == words[:3]
    assert [w for w in result[3:] if w] == ["604", "123", "456"]
    assert result[3] == "604"
    assert result[4] == ""


def test_digits_in_pairs():
    # PESEL 44051401359 czytany parami i pojedynczymi cyframi.
    words = "czterdzieści cztery zero pięć czternaście zero jeden trzydzieści pięć dziewięć".split()

    result = normalize(words, PL)

    assert "".join(result) == "44051401359"
    assert pii_words(result, PL) == set(range(len(words)))
    assert find_pii(result, PL)[0].type is PiiType.PESEL


def test_english_numbers():
    assert normalize("six oh four one two three".split(), EN) == list("604123")
    assert normalize(["twenty", "three"], EN) == ["23", ""]


def test_thousands_multiply():
    assert normalize("dwa tysiące pięć".split(), PL) == ["2005", "", ""]
    assert normalize("tysiąc dziewięćset osiemdziesiątego".split(), PL) == ["1980", "", ""]


def test_punctuation_and_digits_are_kept_apart():
    assert normalize(["Trzy,", "604", "pięć."], PL) == ["3", "604", "5"]


def test_spoken_email():
    words = "jan kropka kowalski małpa gmail kropka com".split()

    result = normalize(words, PL)

    assert result == ["jan", ".", "kowalski", "@", "gmail", ".", "com"]
    assert [(s.start, s.end, s.type) for s in find_pii(result, PL)] == [(0, 7, PiiType.EMAIL)]


def test_spoken_email_in_english():
    assert normalize("john dot smith at example dot org".split(), EN) == [
        "john",
        ".",
        "smith",
        "@",
        "example",
        ".",
        "org",
    ]


def test_birth_date_in_words():
    words = "urodziłem się pierwszego lutego tysiąc dziewięćset osiemdziesiątego".split()

    spans = find_pii(normalize(words, PL), PL)

    assert [s.type for s in spans] == [PiiType.DATA_URODZENIA]


def test_plain_words_untouched():
    words = "kropka nad i".split()

    assert normalize(words, PL) == words
    assert normalize("it was a dot on the map".split(), EN) == "it was a dot on the map".split()


def test_phone_and_pesel_dictated_digit_by_digit():
    phone = "mój numer sześć zero cztery jeden dwa trzy cztery pięć sześć".split()
    pesel = "pesel cztery cztery zero pięć jeden cztery zero jeden trzy pięć dziewięć".split()

    assert [(s.start, s.end, s.type) for s in find_pii(normalize(phone, PL), PL)] == [
        (2, 11, PiiType.TELEFON)
    ]
    assert [(s.start, s.end, s.type) for s in find_pii(normalize(pesel, PL), PL)] == [
        (1, 12, PiiType.PESEL)
    ]


def test_english_phone_dictated_digit_by_digit():
    words = "my number is six oh four one two three four five six".split()

    result = normalize(words, EN)

    assert [(s.start, s.end, s.type) for s in find_pii(result, EN)] == [(3, 12, PiiType.TELEFON)]
    assert pii_words(result, EN) == set(range(3, 12))


def test_account_number_dictated_digit_by_digit():
    digits = "zero jeden dwa trzy cztery pięć sześć siedem osiem dziewięć".split()
    nrb = "61109010140000071219812874"
    words = ["konto"] + [digits[int(d)] for d in nrb]

    spans = find_pii(normalize(words, PL), PL)

    assert [(s.start, s.end, s.type) for s in spans] == [(1, 27, PiiType.KONTO)]


def test_birth_date_with_two_word_day():
    words = (
        "urodziłem się dwudziestego pierwszego marca tysiąc dziewięćset dziewięćdziesiątego "
        "pierwszego roku"
    ).split()

    result = normalize(words, PL)

    assert result[:6] == ["urodziłem", "się", "21", "", "marca", "1991"]
    assert [(s.start, s.end, s.type) for s in find_pii(result, PL)] == [
        (0, 9, PiiType.DATA_URODZENIA)
    ]


def test_at_and_dot_words_outside_email_stay_words():
    for text, language in (
        ("ta małpa w zoo", PL),
        ("John Smith at the station", EN),
        ("spotkajmy się at noon kropka", PL),
    ):
        assert normalize(text.split(), language) == text.split()


def test_at_needs_domain_after_it():
    assert normalize("jan małpa gmail kropka com".split(), PL)[1] == "@"
    assert normalize("john at example dot org".split(), EN)[1] == "@"
    assert normalize("jan małpa gmail.com".split(), PL)[1] == "@"


def test_chain_of_dots_needs_the_email_to_end_in_domain():
    assert normalize("tak kropka dalej kropka".split(), PL) == "tak kropka dalej kropka".split()
    assert normalize("jan kropka kowalski kropka com".split(), PL)[1] == "."


def test_whisper_split_english_email_with_glued_dots():
    # Whisper small dzieli podyktowany adres tak: kropka przykleja się do następnego słowa.
    words = ["john", ".smith", "at", "example", ".com"]

    result = normalize(words, EN)

    assert result[2] == "@"
    assert [(s.start, s.end, s.type) for s in find_pii(result, EN)] == [(0, 5, PiiType.EMAIL)]


def test_whisper_merged_at_inside_word_is_email():
    words = ["john", ".smithatexample", ".com"]

    result = normalize(words, EN)

    assert len(result) == len(words)
    assert [(s.start, s.end, s.type) for s in find_pii(result, EN)] == [(0, 3, PiiType.EMAIL)]


def test_dotted_words_without_email_shape_stay():
    for words in (["see", ".smith", "at", "noon"], ["the", ".smithatexample", "ends"]):
        assert normalize(words, EN) == words


def test_whisper_split_polish_email_with_glued_dots():
    result = normalize(["jan", ".kowalski", "małpa", "gmail", ".com"], PL)

    assert [(s.start, s.end, s.type) for s in find_pii(result, PL)] == [(0, 5, PiiType.EMAIL)]
