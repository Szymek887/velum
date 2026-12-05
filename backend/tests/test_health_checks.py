import time

from app.health import check_database, check_redis


def test_check_database_returns_false_for_unreachable_host():
    started = time.monotonic()

    result = check_database("postgresql+psycopg://u:p@127.0.0.1:1/x", timeout_s=0.5)

    assert result is False
    assert time.monotonic() - started < 3


def test_check_redis_returns_false_for_unreachable_host():
    started = time.monotonic()

    result = check_redis("redis://127.0.0.1:1/0", timeout_s=0.5)

    assert result is False
    assert time.monotonic() - started < 3
