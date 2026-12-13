"""Napisy SRT i transkrypcja tekstowa wyniku (WF-22).

Powstają z segmentów po przeglądzie: wycięte słowa (``redacted``) są zastąpione znacznikiem
``[usunięto]``, a mówcy mają tylko etykiety „Reporter” i „Mówca N” (etykiety diaryzacji ani
nazwiska nie trafiają do napisów).
"""

from dataclasses import dataclass

from velum_engine.contract import SpeechSegment

REDACTED = "[usunięto]"
REPORTER = "Reporter"
# Typowe ograniczenia napisów: najwyżej 2 linie po 42 znaki, najwyżej 6 s na planszę.
MAX_LINES = 2
MAX_CHARS = 42
MAX_CUE_MS = 6000


@dataclass(frozen=True)
class _Token:
    text: str
    start_ms: int
    end_ms: int


@dataclass
class _Cue:
    start_ms: int
    end_ms: int
    lines: list[str]


def speaker_labels(segments: list[SpeechSegment]) -> dict[str, str]:
    """Etykieta każdego mówcy: reporter to „Reporter”, pozostali „Mówca 1”, „Mówca 2”, …
    w kolejności pierwszej wypowiedzi."""
    labels: dict[str, str] = {}
    others = 0
    for segment in sorted(segments, key=lambda s: (s.start_ms, s.end_ms)):
        if segment.speaker in labels:
            continue
        if segment.is_reporter:
            labels[segment.speaker] = REPORTER
        else:
            others += 1
            labels[segment.speaker] = f"Mówca {others}"
    return labels


def _tokens(segment: SpeechSegment) -> list[_Token]:
    """Słowa segmentu; ciąg wyciętych słów staje się jednym znacznikiem ``[usunięto]``.

    Segment osoby postronnej bez słów jest w renderze wycięty w całości (``redacted_spans``),
    więc to jeden znacznik; segment reportera bez słów nie daje nic."""
    if not segment.words and not segment.is_reporter and segment.end_ms > segment.start_ms:
        return [_Token(REDACTED, segment.start_ms, segment.end_ms)]
    tokens: list[_Token] = []
    previous_redacted = False
    for word in segment.words:
        if word.redacted:
            if previous_redacted:
                last = tokens[-1]
                tokens[-1] = _Token(REDACTED, last.start_ms, max(last.end_ms, word.end_ms))
            else:
                tokens.append(_Token(REDACTED, word.start_ms, word.end_ms))
            previous_redacted = True
            continue
        previous_redacted = False
        text = word.text.strip()
        if text:
            tokens.append(_Token(text, word.start_ms, word.end_ms))
    return tokens


def _ordered(segments: list[SpeechSegment]) -> list[SpeechSegment]:
    return sorted(segments, key=lambda s: (s.start_ms, s.end_ms))


def _cues(segment: SpeechSegment, label: str) -> list[_Cue]:
    """Plansze jednego segmentu: zawijanie słów w linie i podział po 2 liniach albo 6 s."""
    prefix = f"{label}: "
    cues: list[_Cue] = []
    cue: _Cue | None = None
    for token in _tokens(segment):
        if cue is not None and token.end_ms - cue.start_ms > MAX_CUE_MS:
            cue = None
        if cue is not None:
            candidate = f"{cue.lines[-1]} {token.text}"
            if len(candidate) <= MAX_CHARS:
                cue.lines[-1] = candidate
            elif len(cue.lines) < MAX_LINES:
                cue.lines.append(token.text)
            else:
                cue = None
        if cue is None:
            cue = _Cue(token.start_ms, token.end_ms, [prefix + token.text])
            cues.append(cue)
        # Pojedynczy token może trwać dłużej niż 6 s (długi ciąg wyciętych słów albo słowo
        # z rozjechanym czasem), więc koniec planszy jest przycinany do limitu.
        cue.end_ms = min(max(cue.end_ms, token.end_ms), cue.start_ms + MAX_CUE_MS)
    return cues


def _stamp(ms: int) -> str:
    ms = max(ms, 0)
    hours, rest = divmod(ms, 3_600_000)
    minutes, rest = divmod(rest, 60_000)
    seconds, millis = divmod(rest, 1000)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d},{millis:03d}"


def to_srt(segments: list[SpeechSegment]) -> str:
    labels = speaker_labels(segments)
    blocks: list[str] = []
    for segment in _ordered(segments):
        for cue in _cues(segment, labels[segment.speaker]):
            body = "\n".join(cue.lines)
            blocks.append(
                f"{len(blocks) + 1}\n{_stamp(cue.start_ms)} --> {_stamp(cue.end_ms)}\n{body}\n"
            )
    return "\n".join(blocks)


def to_text(segments: list[SpeechSegment]) -> str:
    """Transkrypcja: jedna linia na segment, poprzedzona etykietą mówcy."""
    labels = speaker_labels(segments)
    lines = []
    for segment in _ordered(segments):
        tokens = _tokens(segment)
        if tokens:
            lines.append(f"{labels[segment.speaker]}: " + " ".join(t.text for t in tokens))
    return "".join(line + "\n" for line in lines)
