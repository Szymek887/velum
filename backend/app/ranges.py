"""Nagłówek ``Range`` (RFC 9110, rozdz. 14.2) dla odtwarzania podglądów.

Obsługiwany jest jeden zakres bajtów; kilka zakresów naraz (``multipart/byteranges``)
odtwarzacze nie wysyłają, więc odpowiedź to 416.
"""

import re

_SINGLE = re.compile(r"bytes=(\d*)-(\d*)")


class RangeNotSatisfiable(ValueError):
    pass


def parse_range(header: str | None, size: int) -> tuple[int, int] | None:
    """Zakres ``(początek, koniec)`` włącznie albo ``None`` (cały plik)."""
    if header is None:
        return None
    match = _SINGLE.fullmatch(header.strip())
    if match is None:
        raise RangeNotSatisfiable("Nieobsługiwany zakres")
    first, last = match.groups()
    if not first and not last:
        raise RangeNotSatisfiable("Nieobsługiwany zakres")
    if not first:
        # Ostatnie ``last`` bajtów.
        length = int(last)
        if length == 0 or size == 0:
            raise RangeNotSatisfiable("Pusty zakres")
        return max(0, size - length), size - 1
    start = int(first)
    end = int(last) if last else size - 1
    if start >= size or end < start:
        raise RangeNotSatisfiable("Zakres poza plikiem")
    return start, min(end, size - 1)
