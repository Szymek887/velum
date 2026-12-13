"""Dane osobowe w transkrypcji: oznaczanie słów i przedziały czasu do wycięcia (WF-20)."""

import re
from itertools import groupby

import numpy as np

from velum_engine.audio.settings import SAMPLE_RATE, AudioSettings
from velum_engine.audio.spoken import normalize
from velum_engine.contract import Language, SpeechSegment, Word
from velum_engine.pii import PiiType, find_pii, pii_words


def _turns(segments: list[SpeechSegment]) -> list[list[SpeechSegment]]:
    """Sąsiednie segmenty tego samego mówcy; numer przecięty granicą fragmentu to jeden ciąg."""
    return [list(group) for _, group in groupby(segments, key=lambda s: (s.speaker, s.is_reporter))]


def _language(turn: list[SpeechSegment]) -> Language:
    languages = {s.language or Language.AUTO for s in turn}
    return languages.pop() if len(languages) == 1 else Language.AUTO


def _types(words: list[str], language: Language) -> dict[int, str]:
    """Typ danych osobowych każdego słowa do zamaskowania (indeks słowa -> typ)."""
    types: dict[int, str] = {}
    current = list(words)
    # Słowa z przegranych kandydatów (nakładających się) mają typ dopiero po wyłączeniu
    # wybranych trafień; pętla kończy się, bo każdy obrót oznacza co najmniej jedno słowo.
    while True:
        spans = find_pii(current, language)
        new = {i: s.type.value for s in spans for i in range(s.start, s.end)}
        if not new:
            break
        types |= new
        for i in new:
            current[i] = ""
    for i in pii_words(words, language) - types.keys():
        types[i] = _nearest(types, i)
    return types


def _nearest(types: dict[int, str], index: int) -> str:
    """Typ najbliższego oznaczonego słowa; zapas dla słowa wskazanego tylko przez ``pii_words``."""
    return types[min(types, key=lambda i: abs(i - index))] if types else "dane_osobowe"


# ``pii_type`` słowa niezrozumiałego (poniżej progu pewności rozpoznania), nie ``PiiType``.
UNSURE = "niezrozumiale"


def _unsure(word: Word, segment: SpeechSegment, settings: AudioSettings) -> bool:
    """Słowo osoby postronnej rozpoznane z małą pewnością: może zawierać daną osobową."""
    return (
        not segment.is_reporter
        and word.probability is not None
        and word.probability < settings.asr_unsure
    )


def _mark(word: Word, pii_type: str) -> None:
    word.is_pii = True
    word.pii_type = pii_type
    word.redacted = True


# Numery w mowie (tylko tu, nie w tekście z kadru): ciąg cyfr podyktowany w grupach jest
# wycinany bez sumy kontrolnej, bo ASR myli pojedyncze cyfry i gubi grupy (NF-05).
MIN_NUMBER_DIGITS = 6
# Po słowie kluczowym wycinany jest już krótszy ciąg (część numeru) ...
MIN_KEYWORD_DIGITS = 3
# ... jeśli zaczyna się najdalej tyle słów po nim („mój PESEL to 850…”).
KEYWORD_REACH = 3
# Słowa kluczowe numeru i typ numeru (``None``: typ z rozpoznania albo z długości): całe
# słowa oraz początki słów odmienianych.
_KEYWORD_WORDS: dict[str, PiiType | None] = {
    "tel": PiiType.TELEFON,
    "konto": PiiType.KONTO,
    "konta": PiiType.KONTO,
    "kontem": PiiType.KONTO,
    "koncie": PiiType.KONTO,
    "nip": PiiType.DOKUMENT,
    "nr": None,
}
_KEYWORD_STEMS: tuple[tuple[str, PiiType | None], ...] = (
    ("pesel", PiiType.PESEL),
    ("telefon", PiiType.TELEFON),
    ("komórk", PiiType.TELEFON),
    ("komork", PiiType.TELEFON),
    ("phone", PiiType.TELEFON),
    ("rachun", PiiType.KONTO),
    ("account", PiiType.KONTO),
    ("dowod", PiiType.DOKUMENT),
    ("dowód", PiiType.DOKUMENT),
    ("paszport", PiiType.DOKUMENT),
    ("passport", PiiType.DOKUMENT),
    ("legitymac", PiiType.DOKUMENT),
    ("regon", PiiType.DOKUMENT),
    ("numer", None),
    ("number", None),
)
# Słowa wtrącone między grupami numeru („eee”), po których dalsze cyfry należą do numeru.
_FILLERS = {"eee", "yyy", "hmm", "mmm", "eh", "uh", "um", "i", "a", "and", "oraz"}
# Kwota to nie numer: ciąg cyfr przed nazwą waluty zostaje.
_CURRENCIES = {"zł", "złotych", "złote", "złoty", "pln", "euro", "eur", "dolarów", "usd"}
_NUMBER = re.compile(r"\+?\d+")
_SEPARATORS = re.compile(r"[\-./()]")


def _digits(word: str) -> str | None:
    """Cyfry słowa będącego grupą numeru („850”, „17.”, „+48”) albo ``None``."""
    text = _SEPARATORS.sub("", word.strip(" ,;:!?\"'„”«»"))
    return text.lstrip("+") if text and _NUMBER.fullmatch(text) else None


def _keyword(word: str) -> tuple[bool, PiiType | None]:
    key = word.strip(" ,;:!?\"'„”«».").lower()
    if key in _KEYWORD_WORDS:
        return True, _KEYWORD_WORDS[key]
    for stem, kind in _KEYWORD_STEMS:
        if key.startswith(stem):
            return True, kind
    return False, None


def _runs(words: list[str]) -> list[tuple[int, int, int]]:
    """Ciągi grup cyfr (początek, koniec, liczba cyfr); słowa pochłonięte przez liczbę
    zapisaną słowami (puste) należą do ciągu."""
    runs: list[tuple[int, int, int]] = []
    i = 0
    while i < len(words):
        if not _digits(words[i]):
            i += 1
            continue
        start, count = i, 0
        while i < len(words) and (not words[i] or _digits(words[i])):
            count += len(_digits(words[i]) or "")
            i += 1
        runs.append((start, i, count))
    return runs


def _guess(digits: int) -> PiiType:
    return {11: PiiType.PESEL, 9: PiiType.TELEFON, 26: PiiType.KONTO}.get(digits, PiiType.DOKUMENT)


def _spoken_numbers(words: list[str], types: dict[int, str]) -> dict[int, str]:
    """Typy słów ciągów cyfr do wycięcia w mowie bez sumy kontrolnej.

    Ciąg co najmniej ``MIN_NUMBER_DIGITS`` cyfr (po sklejeniu grup) jest wycinany zawsze, a po
    słowie kluczowym (pesel, telefon, numer, konto, dowód…) już od ``MIN_KEYWORD_DIGITS`` cyfr,
    razem z dalszymi grupami oddzielonymi jednym wtrąceniem („850 312 044 eee 17”). Ciąg przed
    nazwą waluty to kwota i zostaje."""
    found: dict[int, str] = {}
    previous_end: int | None = None  # koniec ostatniego wyciętego ciągu po słowie kluczowym
    previous_kind: str | None = None
    for start, end, count in _runs(words):
        before = [j for j in range(start - 1, -1, -1) if words[j]][:KEYWORD_REACH]
        hits = [_keyword(words[j]) for j in before]
        keyword = any(hit for hit, _ in hits)
        kind = next((k.value for hit, k in hits if hit and k is not None), None)
        after = next((words[j] for j in range(end, len(words)) if words[j]), "")
        if after.strip(" ,;:!?.").lower() in _CURRENCIES:
            previous_end = None
            continue
        tail = (
            previous_end is not None
            and start - previous_end <= 1
            and all(
                words[j].strip(" ,;:!?.").lower() in _FILLERS for j in range(previous_end, start)
            )
        )
        if tail:
            kind = previous_kind
        elif not (count >= MIN_NUMBER_DIGITS or (keyword and count >= MIN_KEYWORD_DIGITS)):
            previous_end = None
            continue
        if kind is None:
            known = [types[j] for j in range(start, end) if j in types]
            kind = known[0] if known else _guess(count).value
        first = previous_end if tail else start
        for j in range(first, end):
            found[j] = kind
        previous_end, previous_kind = (end, kind) if (keyword or tail) else (None, None)
    return found


def mark_pii(segments: list[SpeechSegment], settings: AudioSettings) -> None:
    """Oznacza słowa z danymi osobowymi do wycięcia; dane szuka w całej turze mówcy."""
    for turn in _turns(segments):
        words = [w for segment in turn for w in segment.words]
        if not words:
            continue
        normalized = normalize([w.text for w in words], _language(turn))
        types = _types(normalized, _language(turn))
        types |= _spoken_numbers(normalized, types)
        previous: str | None = None
        for i, word in enumerate(words):
            kind = types.get(i)
            # Słowo pochłonięte przez liczbę zapisaną słowami należy do jej trafienia.
            if kind is None and not normalized[i] and previous is not None:
                kind = previous
            previous = kind
            if kind is None and _unsure(word, turn[0], settings):
                kind = UNSURE
            if kind is not None:
                _mark(word, kind)


def _bounds(segment: SpeechSegment, segments: list[SpeechSegment]) -> tuple[int, int]:
    """Granice (ms), poza które dopełnienie słowa nie wychodzi: mowa innego mówcy (reportera i
    osoby postronnej nie mieszamy). Bez sąsiada dopełnienie może wyjść poza własny segment,
    bo koniec segmentu wyznacza VAD, a energia ostatniego słowa bywa dłuższa. Gdy inny segment
    nakłada się na ten, obowiązują granice własnego segmentu."""
    other = [
        s for s in segments if (s.speaker, s.is_reporter) != (segment.speaker, segment.is_reporter)
    ]
    if any(s.start_ms < segment.end_ms and s.end_ms > segment.start_ms for s in other):
        return segment.start_ms, segment.end_ms
    before = max((s.end_ms for s in other if s.end_ms <= segment.start_ms), default=0)
    after = min((s.start_ms for s in other if s.start_ms >= segment.end_ms), default=2**62)
    return before, after


def redacted_spans(segments: list[SpeechSegment], pad_ms: int) -> list[tuple[int, int]]:
    """Przedziały (ms) do wycięcia: słowa oznaczone ``redacted`` poszerzone o ``pad_ms`` z obu
    stron (nie w mowę innego mówcy; poza sygnał sięga to tylko przycięcie przy renderze) i
    złączone, gdy się stykają albo nakładają.

    Segment osoby postronnej bez słów (Whisper nic nie odczytał) jest wycinany w całości jak
    słowo niezrozumiałe: treść jest nieznana, a może zawierać dane osobowe (zasada
    ostrożności); głos i tak jest zmieniany. Redaktor przywróci go w M6."""
    ranges = [
        (s.start_ms, s.end_ms)
        for s in segments
        if not s.is_reporter and not s.words and s.end_ms > s.start_ms
    ]
    for segment in segments:
        low, high = _bounds(segment, segments)
        ranges += [
            (max(low, w.start_ms - pad_ms), min(high, w.end_ms + pad_ms))
            for w in segment.words
            if w.redacted
        ]
    ranges.sort()
    merged: list[tuple[int, int]] = []
    for start, end in ranges:
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


# Najdalej, o ile przesuwamy koniec słowa za jego czas z Whispera (ms), próg energii ramki
# względem szczytu słowa (dB) i długość ramki (ms).
MAX_TAIL_MS = 500
TAIL_FLOOR_DB = -30.0
_FRAME_MS = 10
# Najdłuższa cichsza przerwa (w ramkach) wewnątrz ogona słowa.
MAX_GAP_FRAMES = 10


def _peak_rms(x: np.ndarray, frame: int) -> float:
    """Największa wartość skuteczna ramki (szczyt próbki zawyżałby próg o współczynnik szczytu)."""
    count = max(len(x) // frame, 1)
    return float(np.sqrt((x[: count * frame].reshape(count, -1) ** 2).mean(axis=1)).max())


def extend_word_ends(
    segments: list[SpeechSegment], mono: np.ndarray, settings: AudioSettings
) -> None:
    """Wydłuża koniec wyciętych słów o ciągłą energię mowy, która następuje zaraz po nim.

    Whisper często skraca koniec słowa (np. końcówkę liczebnika), a wystający kawałek zostałby
    słyszalny. Koniec nie wychodzi poza ``MAX_TAIL_MS`` ani w mowę innego mówcy. Następnego
    słowa tego mówcy nie szanuje: czasy słów Whispera przylegają do siebie, więc nie wskazują,
    gdzie kończy się energia słowa, a pozostawiony kawałek danej osobowej jest groźniejszy niż
    sąsiedniego słowa."""
    frame = SAMPLE_RATE * _FRAME_MS // 1000
    for segment in segments:
        _, high = _bounds(segment, segments)
        for word in segment.words:
            if not word.redacted:
                continue
            limit = min(word.end_ms + MAX_TAIL_MS, high)
            body = mono[word.start_ms * SAMPLE_RATE // 1000 : word.end_ms * SAMPLE_RATE // 1000]
            if limit <= word.end_ms or body.size == 0:
                continue
            floor = _peak_rms(body, frame) * 10 ** (TAIL_FLOOR_DB / 20)
            end, quiet, position = word.end_ms, 0, word.end_ms
            while position + _FRAME_MS <= limit and quiet < MAX_GAP_FRAMES:
                chunk = mono[
                    position * SAMPLE_RATE // 1000 : position * SAMPLE_RATE // 1000 + frame
                ]
                position += _FRAME_MS
                if chunk.size == 0:
                    break
                if float(np.sqrt(np.mean(chunk**2))) > floor:
                    end, quiet = position, 0
                else:
                    quiet += 1  # przerwa wewnątrz słowa (zwarcie, szczelina) nie kończy ogona
            word.end_ms = end
