"""Sprawdzanie dostępności zależności (baza danych, Redis) dla kontroli gotowości."""

import logging
import math

import redis
from sqlalchemy import create_engine, text

logger = logging.getLogger(__name__)


def check_database(url: str, timeout_s: float = 2.0) -> bool:
    """Zwraca True, gdy baza odpowiada na SELECT 1; nigdy nie rzuca wyjątku."""
    engine = create_engine(url, connect_args={"connect_timeout": max(2, math.ceil(timeout_s))})
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        return True
    except Exception as exc:
        logger.warning("Baza danych niedostępna: %s", type(exc).__name__)
        return False
    finally:
        engine.dispose()


def check_redis(url: str, timeout_s: float = 2.0) -> bool:
    """Zwraca True, gdy Redis odpowiada na PING; nigdy nie rzuca wyjątku."""
    client = redis.Redis.from_url(url, socket_connect_timeout=timeout_s, socket_timeout=timeout_s)
    try:
        return bool(client.ping())
    except Exception as exc:
        logger.warning("Redis niedostępny: %s", type(exc).__name__)
        return False
    finally:
        client.close()
