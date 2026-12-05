"""Jedyne źródło bieżącego czasu w aplikacji (podmieniane w testach)."""

from datetime import UTC, datetime


def utcnow() -> datetime:
    return datetime.now(UTC)
