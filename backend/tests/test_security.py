import pytest

from app.security import passwords


def test_password_hash_uses_argon2id():
    assert passwords.hash_password("x" * 12).startswith("$argon2id$")


def test_verify_password_accepts_correct_and_rejects_wrong():
    password_hash = passwords.hash_password("poprawne-haslo-123")

    assert passwords.verify_password(password_hash, "poprawne-haslo-123") is True
    assert passwords.verify_password(password_hash, "bledne-haslo-1234") is False


def test_verify_password_rejects_malformed_hash():
    assert passwords.verify_password("nie-skrot", "cokolwiek-123") is False


def test_validate_new_password_rejects_too_short_and_too_long():
    with pytest.raises(ValueError, match="od 12 do 128 znaków"):
        passwords.validate_new_password("x" * 11)
    with pytest.raises(ValueError, match="od 12 do 128 znaków"):
        passwords.validate_new_password("x" * 129)

    passwords.validate_new_password("x" * 12)
    passwords.validate_new_password("x" * 128)


def test_generated_temporary_password_is_valid_and_random():
    first = passwords.generate_temporary_password()

    passwords.validate_new_password(first)
    assert first != passwords.generate_temporary_password()
