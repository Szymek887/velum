"""Liczby i znaki wypowiedziane słowami na zapis cyfrowy, żeby reguły ``pii`` widziały
numery i adresy e-mail z transkrypcji (WF-20).

Zamiana służy tylko wykrywaniu: wynik ma tyle samo słów co wejście (indeksy zachowane), a słowa
pochłonięte przez liczbę wielosłowową zostają puste.
"""

import re
from collections.abc import Sequence

from velum_engine.contract import Language

# Rząd słowa: jedności i nastki 1, dziesiątki 2, setki 3, tysiące 4. Kolejne słowo o niższym
# rzędzie dolicza się do liczby, o nie niższym zaczyna nową.
_UNIT, _TEN, _HUNDRED, _THOUSAND = 1, 2, 3, 4
_ADJECTIVE_ENDINGS = ("y", "a", "e", "ego", "ej", "emu", "ym", "ą")
_SOFT_ENDINGS = ("i", "a", "e", "iego", "iej", "iemu", "im", "ą")


def _polish() -> dict[str, tuple[int, int]]:
    words: dict[str, tuple[int, int]] = {}

    def add(forms: str, value: int, order: int) -> None:
        for form in forms.split():
            words[form] = (value, order)

    def ordinal(stem: str, value: int, order: int, endings=_ADJECTIVE_ENDINGS) -> None:
        for ending in endings:
            words[stem + ending] = (value, order)

    add("zero", 0, _UNIT)
    add("jeden jedna jedno jednego jednej jednym", 1, _UNIT)
    add("dwa dwie dwóch dwoje", 2, _UNIT)
    add("trzy trzech", 3, _UNIT)
    add("cztery czterech", 4, _UNIT)
    for form, value in (("pięć", 5), ("sześć", 6), ("siedem", 7), ("osiem", 8), ("dziewięć", 9)):
        add(form, value, _UNIT)
    add("dziesięć", 10, _UNIT)
    for form, value in zip(
        "jedenaście dwanaście trzynaście czternaście piętnaście szesnaście siedemnaście "
        "osiemnaście dziewiętnaście".split(),
        range(11, 20),
        strict=True,
    ):
        add(form, value, _UNIT)
    for form, value in zip(
        "dwadzieścia trzydzieści czterdzieści pięćdziesiąt sześćdziesiąt siedemdziesiąt "
        "osiemdziesiąt dziewięćdziesiąt".split(),
        range(20, 100, 10),
        strict=True,
    ):
        add(form, value, _TEN)
    for form, value in zip(
        "sto dwieście trzysta czterysta pięćset sześćset siedemset osiemset dziewięćset".split(),
        range(100, 1000, 100),
        strict=True,
    ):
        add(form, value, _HUNDRED)

    # Formy fleksyjne liczebników porządkowych (daty urodzenia: „pierwszego lutego”).
    ordinal("pierwsz", 1, _UNIT)
    ordinal("drug", 2, _UNIT)
    ordinal("trzec", 3, _UNIT, _SOFT_ENDINGS)
    ordinal("czwart", 4, _UNIT)
    ordinal("piąt", 5, _UNIT)
    ordinal("szóst", 6, _UNIT)
    ordinal("siódm", 7, _UNIT)
    ordinal("ósm", 8, _UNIT)
    ordinal("dziewiąt", 9, _UNIT)
    ordinal("dziesiąt", 10, _UNIT)
    for stem, value in zip(
        "jedenast dwunast trzynast czternast piętnast szesnast siedemnast osiemnast "
        "dziewiętnast".split(),
        range(11, 20),
        strict=True,
    ):
        ordinal(stem, value, _UNIT)
    for stem, value in zip(
        "dwudziest trzydziest czterdziest pięćdziesiąt sześćdziesiąt siedemdziesiąt "
        "osiemdziesiąt dziewięćdziesiąt".split(),
        range(20, 100, 10),
        strict=True,
    ):
        ordinal(stem, value, _TEN)
    return words


def _english() -> dict[str, tuple[int, int]]:
    words: dict[str, tuple[int, int]] = {"zero": (0, _UNIT), "oh": (0, _UNIT)}
    ones = (
        "one two three four five six seven eight nine ten eleven twelve thirteen fourteen "
        "fifteen sixteen seventeen eighteen nineteen"
    ).split()
    for value, form in enumerate(ones, start=1):
        words[form] = (value, _UNIT)
    tens = "twenty thirty forty fifty sixty seventy eighty ninety".split()
    for value, form in zip(range(20, 100, 10), tens, strict=True):
        words[form] = (value, _TEN)
    return words


_NUMBERS = {
    Language.PL: _polish(),
    Language.EN: _english(),
}
_NUMBERS[Language.AUTO] = {**_NUMBERS[Language.EN], **_NUMBERS[Language.PL]}
# Mnożniki: „dwa tysiące”, „sto tysięcy”, „six hundred”.
_MULTIPLIERS = {
    Language.PL: {"tysiąc": 1000, "tysiące": 1000, "tysięcy": 1000},
    Language.EN: {"hundred": 100, "thousand": 1000},
}
_MULTIPLIERS[Language.AUTO] = {**_MULTIPLIERS[Language.PL], **_MULTIPLIERS[Language.EN]}
_MULTIPLIER_ORDER = {100: _HUNDRED, 1000: _THOUSAND}

_AT = {"małpa", "małpka", "at"}
_DOT = {"kropka", "dot"}
_DOMAIN = re.compile(
    r"(.*\.)?(com|pl|org|net|eu|edu|gov|io|info|de|uk|co|ru|fr|it|cz|sk)", re.IGNORECASE
)
# Ile słów za „kropka” szukamy „małpy”, gdy kropka stoi w części lokalnej adresu.
_AT_LOOKAHEAD = 3


def _key(word: str) -> str:
    return word.strip(" ,;:!?\"'„”«».").lower()


def _numbers(words: Sequence[str], language: Language) -> list[str]:
    """Ciągi liczebników na cyfry: pierwsze słowo ciągu dostaje liczbę, kolejne ``""``."""
    values, multipliers = _NUMBERS[language], _MULTIPLIERS[language]
    result = list(words)
    first = -1  # indeks pierwszego słowa liczby w toku
    base = group = 0  # tysiące już zamknięte i bieżąca grupa poniżej tysiąca
    order = 0

    def close() -> None:
        nonlocal first, base, group, order
        if first >= 0:
            result[first] = str(base + group)
        first, base, group, order = -1, 0, 0, 0

    for i, word in enumerate(words):
        key = _key(word)
        if key in multipliers:
            factor = multipliers[key]
            rank = _MULTIPLIER_ORDER[factor]
            if first >= 0 and order >= rank:
                close()
            if first < 0:
                first = i
            else:
                result[i] = ""
            if factor == 1000:
                base, group = base + (group or 1) * 1000, 0
            else:
                group = (group or 1) * factor
            order = rank
        elif key in values:
            value, rank = values[key]
            if first >= 0 and rank < order:
                group += value
                result[i] = ""
            else:
                close()
                first, group = i, value
            order = rank
        else:
            close()
            continue
        if word.rstrip().endswith((".", "!", "?")):
            close()
    close()
    return result


def _is_domain(word: str) -> bool:
    return bool(_DOMAIN.fullmatch(_key(word)))


def _dotted_domain(word: str) -> bool:
    """Końcówka adresu z kropką przyklejoną z przodu przez rozpoznawanie mowy (``.com``)."""
    stripped = word.strip(" ,;:!?\"'„”«»")
    return stripped.startswith(".") and _is_domain(stripped[1:])


def _glued_at(words: Sequence[str]) -> list[str]:
    """Słowo z „at”/„małpa” sklejone z częścią lokalną i domeną (``.smithatexample``), a za nim
    końcówka ``.com``: do wykrywania zamieniamy je na adres ze znakiem ``@``. Zapas na ostrożność:
    lepiej wyciąć coś więcej niż zostawić adres."""
    result = list(words)
    for i in range(len(words) - 1):
        word = words[i]
        if not word.startswith(".") or not _dotted_domain(words[i + 1]):
            continue
        for marker in ("małpa", "małpka", "at"):
            cut = word.lower().rfind(marker)
            if cut > 1 and cut + len(marker) < len(word):
                result[i] = word[:cut] + "@" + word[cut + len(marker) :]
                break
    return result


def _symbols(words: Sequence[str]) -> list[str]:
    """„małpa” i „kropka” w adresie e-mail na „@” i „.”; poza adresem zostają słowami."""
    keys = [_key(w) for w in words]

    def at_mark(i: int) -> bool:
        # „małpa” między dwoma słowami, a za domeną: „gmail.com” albo „gmail kropka com”.
        if keys[i] not in _AT or not 0 < i < len(words) - 1:
            return False
        if _is_domain(words[i + 1]):
            return True
        # Whisper przykleja kropkę do następnego słowa: „example” „.com”.
        if i + 2 < len(words) and _dotted_domain(words[i + 2]):
            return True
        rest = range(i + 2, min(len(words) - 1, i + 2 + _AT_LOOKAHEAD))
        return any(keys[j] in _DOT and _is_domain(words[j + 1]) for j in rest)

    def dot_mark(i: int) -> bool:
        if keys[i] not in _DOT or not 0 < i < len(words) - 1:
            return False
        chained = i + 2 < len(words) and dot_mark(i + 2)
        local_part = any(at_mark(j) for j in range(i + 2, min(len(words), i + 2 + _AT_LOOKAHEAD)))
        return _is_domain(words[i + 1]) or chained or local_part

    result = list(words)
    for i in range(len(words)):
        if at_mark(i):
            result[i] = "@"
        elif dot_mark(i):
            result[i] = "."
    return result


def normalize(words: Sequence[str], language: Language) -> list[str]:
    """Słowa do wykrywania danych osobowych: liczby i znaki adresów zapisane cyframi i znakami.

    Wynik ma tyle samo słów co ``words``; słowo pochłonięte przez liczbę zaczętą wcześniej
    jest puste."""
    return _symbols(_glued_at(_numbers(words, language)))
