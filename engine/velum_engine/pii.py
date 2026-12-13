"""Dane osobowe w ciągu słów: tekst z kadru (WF-16, M4) i transkrypcja mowy (WF-20, M5).

Numery (PESEL, telefony, dokumenty, konta) i adresy wykrywają reguły; imiona i nazwiska
modele NER spaCy. Reguły działają na sklejonych sąsiednich słowach, bo OCR i ASR dzielą
numery spacjami i myślnikami. Wynikiem są przedziały indeksów słów bez nakładania.
"""

import re
from bisect import bisect_left, bisect_right
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum
from functools import cache, lru_cache

from velum_engine.contract import Language


class PiiType(StrEnum):
    IMIE_NAZWISKO = "imie_nazwisko"
    PESEL = "pesel"
    DOKUMENT = "dokument"
    TELEFON = "telefon"
    EMAIL = "email"
    ADRES = "adres"
    KONTO = "konto"
    DATA_URODZENIA = "data_urodzenia"


@dataclass(frozen=True)
class Span:
    """Słowa ``words[start:end]``."""

    start: int
    end: int
    type: PiiType


# Najwięcej słów, na które OCR albo mowa może rozbić jeden numer (np. IBAN w grupach po 4).
MAX_PARTS = 8
# Numer podyktowany cyfra po cyfrze (mowa) to nawet 26 krótkich słów (konto) plus ewentualny
# prefiks; okno rośnie do tego limitu tylko dla samych krótkich grup cyfr.
MAX_DIGIT_PARTS = 30
_DIGIT_GROUP = re.compile(r"\+?\d{1,4}")
_SEPARATORS = re.compile(r"[\s\-./()]")
# Granica słów, na której OCR rozbija adres e-mail: przy „@” albo kropce.
_EMAIL_JOINT = ("@", ".")
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(\.[\w-]+)+")
_ID_CARD = re.compile(r"[A-Z]{3}\d{6}")
_PASSPORT = re.compile(r"[A-Z]{2}\d{7}")
# Etykieta sklejona przez OCR z numerem albo nazwą ulicy: „PESEL:…”, „tel.…”, „ul.Długa”.
_LABEL = re.compile(r"([^\W\d_]{2,})[:.](?=\S)")
_POSTAL = re.compile(r"\d{2}-\d{3}")
_POSTAL_HEAD, _POSTAL_TAIL = re.compile(r"\d{2}"), re.compile(r"\d{3}")
_DATE = re.compile(r"\d{1,2}[.\-/]\d{1,2}[.\-/]\d{4}(r\.?)?")
_DAY = re.compile(r"\d{1,2}")
_YEAR = re.compile(r"\d{4}(r\.?)?")
_HOUSE = re.compile(r"\d+[a-zA-Z]?(/\d+[a-zA-Z]?)?")
_STREET = {
    "ul",
    "ulica",
    "ulicę",
    "ulicy",
    "ulicą",
    "ulice",
    "al",
    "aleja",
    "aleje",
    "pl",
    "plac",
    "os",
    "osiedle",
}
_BORN = {"ur", "urodz", "urodzony", "urodzona", "urodzeni", "urodzenia", "born", "dob"}
# Mowa: „urodziłem się 1 lutego 1980”.
_BORN |= {"urodziłem", "urodziłam", "urodził", "urodziła", "urodzilem", "urodzilam"}
_BORN_FILLER = {"się", "sie"}
# Nazwy miesięcy w dacie zapisanej słowami: polskie w dopełniaczu i angielskie.
_MONTHS = {
    *"stycznia lutego marca kwietnia maja czerwca lipca sierpnia września października".split(),
    *"listopada grudnia".split(),
    *"january february march april may june july august september october".split(),
    *"november december jan feb mar apr jun jul aug sep sept oct nov dec".split(),
}
_MAX_STREET_WORDS = 4
_NER_LABELS = {"persName", "PERSON"}
_NER_MODELS = {Language.PL: ("pl_core_news_sm",), Language.EN: ("en_core_web_sm",)}
_NER_MODELS[Language.AUTO] = _NER_MODELS[Language.PL] + _NER_MODELS[Language.EN]


def _clean(word: str) -> str:
    return word.strip(" ,;:!?\"'„”«»")


def _pesel_ok(digits: str) -> bool:
    weights = (1, 3, 7, 9, 1, 3, 7, 9, 1, 3)
    total = sum(int(d) * w for d, w in zip(digits, weights, strict=False))
    return (10 - total % 10) % 10 == int(digits[10])


def _nrb_ok(digits: str) -> bool:
    # IBAN PL: kraj „PL” (25 21) i cyfry kontrolne przeniesione na koniec, reszta mod 97 = 1.
    return int(digits[2:] + "2521" + digits[:2]) % 97 == 1


def _id_card_ok(value: str) -> bool:
    def num(c: str) -> int:
        return int(c) if c.isdigit() else ord(c) - ord("A") + 10

    weights = (7, 3, 1, 9, 7, 3, 1, 7, 3)
    return sum(num(c) * w for c, w in zip(value, weights, strict=True)) % 10 == 0


def _number_type(joined: str) -> PiiType | None:
    """Typ numeru sklejonego z kilku słów (bez separatorów)."""
    upper = joined.upper()
    if upper.startswith("PL") and len(upper) == 28 and upper[2:].isdigit():
        return PiiType.KONTO if _nrb_ok(upper[2:]) else None
    if _ID_CARD.fullmatch(upper):
        return PiiType.DOKUMENT if _id_card_ok(upper) else None
    if _PASSPORT.fullmatch(upper):
        return PiiType.DOKUMENT
    plus = upper.startswith("+")
    digits = upper[1:] if plus else upper
    if not digits.isdigit():
        return None
    if len(digits) == 11 and not plus and _pesel_ok(digits):
        return PiiType.PESEL
    if (
        len(digits) == 9
        or (len(digits) == 11 and digits.startswith("48"))
        or (len(digits) == 13 and digits.startswith("0048"))
    ):
        return PiiType.TELEFON
    if len(digits) == 26:
        return PiiType.KONTO if _nrb_ok(digits) else None
    return None


def _joint(left: str, right: str) -> bool:
    return left.endswith(_EMAIL_JOINT) or right.startswith(_EMAIL_JOINT)


def _letters_then_single_digits(parts: Sequence[str]) -> bool:
    """Słowo z samych liter i dalej same pojedyncze cyfry (mowa), nie seria dokumentu."""
    tail = [p for p in parts[1:] if p]
    return parts[0].isalpha() and len(tail) >= 3 and all(len(p) == 1 and p.isdigit() for p in tail)


def _joined(words: Sequence[str]) -> list[Span]:
    """Numery i adresy e-mail, także rozbite przez OCR albo mowę na kilka sąsiednich słów."""
    clean = [_clean(w) for w in words]
    spans = []
    for start in range(len(words)):
        if not clean[start]:
            continue  # słowo pochłonięte przez liczbę zapisaną słowami (M5)
        parts = 1  # niepuste słowa w oknie; puste nie liczą się do MAX_PARTS
        email = True  # czy wszystkie granice w oknie leżą przy „@” albo kropce
        # Numer liczony bez etykiety sklejonej z pierwszym słowem okna.
        label = _LABEL.match(clean[start])
        first = clean[start][label.end() :] if label else clean[start]
        digit_groups = bool(_DIGIT_GROUP.fullmatch(first))  # same krótkie grupy cyfr w oknie
        for end in range(start + 1, len(words) + 1):
            if clean[end - 1] and end - start > 1:
                parts += 1
                digit_groups = digit_groups and bool(_DIGIT_GROUP.fullmatch(clean[end - 1]))
                if parts > (MAX_DIGIT_PARTS if digit_groups else MAX_PARTS):
                    break
            raw = "".join(clean[start:end])
            if end - start > 1:
                email = email and _joint(clean[end - 2], clean[end - 1])
            if email and _EMAIL.fullmatch(raw):
                spans.append(Span(start, end, PiiType.EMAIL))
            kind = _number_type(_SEPARATORS.sub("", first + "".join(clean[start + 1 : end])))
            if kind is PiiType.DOKUMENT and _letters_then_single_digits(clean[start:end]):
                continue  # „is 6 0 4 …”: słowo i cyfry podyktowane osobno to nie numer dokumentu
            if kind is not None:
                spans.append(Span(start, end, kind))
    return spans


def _key(word: str) -> str:
    return _clean(word).rstrip(".").lower()


def _date_in_words(words: Sequence[str]) -> bool:
    """„1 lutego 1980” albo „February 1, 1980” (trzy słowa)."""
    if len(words) < 3:
        return False
    a, b, c = (_clean(w).lower() for w in words[:3])
    day_first = _DAY.fullmatch(a) and b in _MONTHS
    month_first = a in _MONTHS and _DAY.fullmatch(b)
    return bool((day_first or month_first) and _YEAR.fullmatch(c))


def _street_end(words: Sequence[str], name: int, default: int) -> int:
    """Koniec adresu: słowo z numerem domu w kilku słowach od ``name`` albo ``default``."""
    for j in range(name, min(len(words), name + _MAX_STREET_WORDS)):
        if _HOUSE.fullmatch(_clean(words[j]).rstrip(".")):
            return j + 1
    return default


def _non_empty(words: Sequence[str], start: int, count: int) -> list[int]:
    """Indeksy pierwszych ``count`` niepustych słów od ``start``."""
    found = []
    for j in range(start, len(words)):
        if _clean(words[j]):
            found.append(j)
            if len(found) == count:
                break
    return found


def _with_absorbed(words: Sequence[str], end: int) -> int:
    """Koniec przedziału przesunięty za puste słowa pochłonięte przez ostatnią liczbę."""
    while end < len(words) and not _clean(words[end]):
        end += 1
    return end


def _addresses_and_dates(words: Sequence[str]) -> list[Span]:
    spans = []
    for i, word in enumerate(words):
        key, clean = _key(word), _clean(word)
        glued = _LABEL.match(clean)
        if glued and glued.group(1).lower() in _STREET:
            # „ul.Długa 5”: nazwa ulicy jest w tym samym słowie co przedrostek.
            spans.append(Span(i, _street_end(words, i + 1, i + 1), PiiType.ADRES))
        elif key in _STREET and i + 1 < len(words):
            spans.append(Span(i, _street_end(words, i + 1, i + 2), PiiType.ADRES))
        if _POSTAL.fullmatch(clean):
            spans.append(Span(i, min(len(words), i + 2), PiiType.ADRES))
        elif (
            _POSTAL_HEAD.fullmatch(clean)
            and i + 1 < len(words)
            and _POSTAL_TAIL.fullmatch(_clean(words[i + 1]))
        ):
            # Kod pocztowy z odstępem zamiast myślnika: „00 950 Warszawa”.
            spans.append(Span(i, min(len(words), i + 3), PiiType.ADRES))
        if key in _BORN:
            # Słowa pochłonięte przez liczbę zapisaną słowami (puste) są pomijane.
            nxt = _non_empty(words, i + 1, 4)
            if nxt and _key(words[nxt[0]]) in _BORN_FILLER:
                nxt = nxt[1:]  # „urodziłem się” — słowo „się” nie należy do daty
            if nxt and _DATE.fullmatch(_clean(words[nxt[0]])):
                spans.append(Span(i, _with_absorbed(words, nxt[0] + 1), PiiType.DATA_URODZENIA))
            elif len(nxt) >= 3 and _date_in_words([words[j] for j in nxt[:3]]):
                spans.append(Span(i, _with_absorbed(words, nxt[2] + 1), PiiType.DATA_URODZENIA))
    return spans


@cache
def _nlp(name: str):
    import spacy

    # Tylko rozpoznawanie nazw własnych; reszta potoku jest zbędna i spowalnia.
    return spacy.load(name, exclude=["parser", "lemmatizer", "attribute_ruler", "senter"])


class _WordIndex:
    """Słowa sklejone spacjami w tekst dla NER i przeliczanie znaków z powrotem na słowa."""

    def __init__(self, words: Sequence[str]) -> None:
        self.starts: list[int] = []
        self.ends: list[int] = []
        position = 0
        for word in words:
            self.starts.append(position)
            self.ends.append(position + len(word))
            position += len(word) + 1
        self.text = " ".join(words)

    def words(self, start_char: int, end_char: int) -> tuple[int, int]:
        """Słowa ``[first, last)`` pokrywające znaki ``[start_char, end_char)``."""
        first = bisect_right(self.ends, start_char)
        last = bisect_left(self.starts, end_char)
        return first, last


def _title(word: str) -> str:
    return word.title() if word.isupper() and len(word) > 1 else word


def _names(words: Sequence[str], language: Language) -> list[Span]:
    # Modele NER prawie nie rozpoznają nazwisk wersalikami („KALLE VISTER”, częste na
    # plakatach i listach kandydatów), więc tekst z wersalikami sprawdzają też po zamianie
    # na zapis tytułowy; indeksy słów się nie zmieniają. Z tej wersji liczy się tylko imię
    # z nazwiskiem (co najmniej dwa słowa): pojedyncze słowo wersalikami to zwykle logo albo
    # szyld („VOA”), które model po zamianie bierze za imię.
    variants = [list(words)]
    titled = [_title(w) for w in words]
    if titled != variants[0]:
        variants.append(titled)
    spans = []
    for titled_variant, variant in enumerate(variants):
        index = _WordIndex(variant)
        for name in _NER_MODELS[language]:
            for ent in _nlp(name)(index.text).ents:
                if ent.label_ in _NER_LABELS:
                    first, last = index.words(ent.start_char, ent.end_char)
                    if not titled_variant or last - first >= 2:
                        spans.append(Span(first, last, PiiType.IMIE_NAZWISKO))
    return spans


def _select(candidates: list[Span]) -> list[Span]:
    """Bez nakładania: wygrywa dłuższy przedział, przy remisie wcześniejszy."""
    taken: set[int] = set()
    chosen = []
    for span in sorted(candidates, key=lambda s: (-(s.end - s.start), s.start)):
        indexes = set(range(span.start, span.end))
        if not indexes & taken:
            taken |= indexes
            chosen.append(span)
    return sorted(chosen, key=lambda s: s.start)


@lru_cache(maxsize=4096)
def _candidates(words: tuple[str, ...], language: Language) -> tuple[Span, ...]:
    if not words:
        return ()
    return tuple(_joined(words) + _addresses_and_dates(words) + _names(words, language))


def find_pii(words: Sequence[str], language: Language) -> list[Span]:
    """Dane osobowe w ``words`` bez nakładania; ten sam tekst w kolejnych klatkach liczy się
    raz (pamięć)."""
    return _select(list(_candidates(tuple(words), language)))


def pii_words(words: Sequence[str], language: Language) -> set[int]:
    """Indeksy słów do zamaskowania: suma wszystkich trafień, także nakładających się, bo
    słowo pominięte przy wyborze etykiet nadal może być daną osobową."""
    return {i for s in _candidates(tuple(words), language) for i in range(s.start, s.end)}


def clear_cache() -> None:
    """Czyści pamięć trafień: teksty z jednego zadania nie zostają w pamięci workera."""
    _candidates.cache_clear()
