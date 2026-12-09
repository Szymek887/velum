"""Dane osobowe w transkrypcji: oznaczanie słów i przedziały czasu do wycięcia (WF-20)."""

from itertools import groupby

from velum_engine.audio.settings import AudioSettings
from velum_engine.audio.spoken import normalize
from velum_engine.contract import Language, SpeechSegment, Word
from velum_engine.pii import find_pii, pii_words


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


def mark_pii(segments: list[SpeechSegment], settings: AudioSettings) -> None:
    """Oznacza słowa z danymi osobowymi do wycięcia; dane szuka w całej turze mówcy."""
    for turn in _turns(segments):
        words = [w for segment in turn for w in segment.words]
        if not words:
            continue
        normalized = normalize([w.text for w in words], _language(turn))
        types = _types(normalized, _language(turn))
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
    złączone, gdy się stykają albo nakładają."""
    ranges = []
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
