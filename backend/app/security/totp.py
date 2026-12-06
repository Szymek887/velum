"""Kody TOTP (RFC 6238, NF-11): 6 cyfr, okres 30 s, tolerancja ±1 okres, bez powtórzeń."""

import hmac
import re

import pyotp

from app import clock

ISSUER = "Velum"
INTERVAL_S = 30
_CODE = re.compile(r"\d{6}")


def new_secret() -> str:
    return pyotp.random_base32()


def provisioning_uri(secret: str, login: str) -> str:
    return pyotp.TOTP(secret, interval=INTERVAL_S).provisioning_uri(name=login, issuer_name=ISSUER)


def verify(secret: str, code: str, last_step: int | None) -> int | None:
    """Zwraca krok czasu użytego kodu albo None (kod błędny, zły format lub już użyty)."""
    if not _CODE.fullmatch(code):
        return None
    generator = pyotp.TOTP(secret, interval=INTERVAL_S)
    current = int(clock.utcnow().timestamp()) // INTERVAL_S
    for step in (current, current - 1, current + 1):
        if last_step is not None and step <= last_step:
            continue
        if hmac.compare_digest(generator.generate_otp(step), code):
            return step
    return None
