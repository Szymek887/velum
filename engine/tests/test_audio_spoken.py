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
