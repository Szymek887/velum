"""Hasła: skróty Argon2id (NF-11) i polityka długości (OWASP ASVS 2.1)."""

import secrets

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

MIN_LENGTH = 12
MAX_LENGTH = 128

_hasher = PasswordHasher()

# Skrót losowego hasła: weryfikowany dla nieznanych loginów, żeby czas odpowiedzi
# nie zdradzał, czy konto istnieje.
DUMMY_HASH = _hasher.hash(secrets.token_urlsafe(16))


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except (VerificationError, InvalidHashError):
        return False


def needs_rehash(password_hash: str) -> bool:
    return _hasher.check_needs_rehash(password_hash)


def validate_new_password(password: str) -> None:
    if not MIN_LENGTH <= len(password) <= MAX_LENGTH:
        raise ValueError(f"Hasło musi mieć od {MIN_LENGTH} do {MAX_LENGTH} znaków")


def generate_temporary_password() -> str:
    return secrets.token_urlsafe(12)
