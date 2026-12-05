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


SECRET = "JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP"


def _code_at(moment) -> str:
    import pyotp

    return pyotp.TOTP(SECRET).at(moment)


def test_totp_accepts_current_code_and_returns_step(frozen_clock):
    from app.security import totp

    step = totp.verify(SECRET, _code_at(frozen_clock.now), last_step=None)

    assert step == int(frozen_clock.now.timestamp()) // 30


def test_totp_accepts_previous_period(frozen_clock):
    from datetime import timedelta

    from app.security import totp

    code = _code_at(frozen_clock.now - timedelta(seconds=30))

    assert totp.verify(SECRET, code, last_step=None) is not None


def test_totp_rejects_code_two_periods_old(frozen_clock):
    from datetime import timedelta

    from app.security import totp

    code = _code_at(frozen_clock.now - timedelta(seconds=60))

    assert totp.verify(SECRET, code, last_step=None) is None


def test_totp_rejects_replayed_code(frozen_clock):
    from app.security import totp

    code = _code_at(frozen_clock.now)
    step = totp.verify(SECRET, code, last_step=None)

    assert totp.verify(SECRET, code, last_step=step) is None


def test_totp_rejects_malformed_code(frozen_clock):
    from app.security import totp

    assert totp.verify(SECRET, "12345", last_step=None) is None
    assert totp.verify(SECRET, "abcdef", last_step=None) is None


def test_totp_provisioning_uri_names_issuer_and_login():
    from app.security import totp

    uri = totp.provisioning_uri(SECRET, "jan")

    assert uri.startswith("otpauth://totp/Velum:jan?")
    assert "issuer=Velum" in uri


def test_totp_new_secret_is_valid_base32():
    import base64

    from app.security import totp

    assert len(base64.b32decode(totp.new_secret())) >= 20


def test_field_encryption_roundtrip():
    from app.security import fields

    assert fields.decrypt(fields.encrypt("tajny-sekret")) == "tajny-sekret"


def test_field_encryption_uses_random_nonce():
    from app.security import fields

    assert fields.encrypt("tajny-sekret") != fields.encrypt("tajny-sekret")


def test_field_encryption_does_not_contain_plaintext():
    from app.security import fields

    assert b"tajny-sekret" not in fields.encrypt("tajny-sekret")


def test_field_decryption_rejects_tampered_ciphertext():
    from cryptography.exceptions import InvalidTag

    from app.security import fields

    token = bytearray(fields.encrypt("tajny-sekret"))
    token[-1] ^= 0x01

    with pytest.raises(InvalidTag):
        fields.decrypt(bytes(token))


def test_field_key_must_be_32_bytes(monkeypatch):
    from app.config import get_settings
    from app.security import fields

    monkeypatch.setenv("VELUM_SECRET_KEY", "a3JvdGtp")
    get_settings.cache_clear()
    try:
        with pytest.raises(ValueError, match="32 bajtów"):
            fields.encrypt("x")
    finally:
        get_settings.cache_clear()
