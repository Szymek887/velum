import pytest
from pydantic import ValidationError

from app.config import Settings


def test_settings_read_velum_prefixed_environment(monkeypatch):
    monkeypatch.setenv("VELUM_DATABASE_URL", "postgresql+psycopg://u:p@db:5432/velum")
    monkeypatch.setenv("VELUM_REDIS_URL", "redis://redis:6379/0")

    settings = Settings()

    assert settings.database_url == "postgresql+psycopg://u:p@db:5432/velum"
    assert settings.redis_url == "redis://redis:6379/0"


def _settings(**overrides) -> Settings:
    return Settings(
        database_url="postgresql+psycopg://u:p@db:5432/velum",
        redis_url="redis://redis:6379/0",
        master_key_file="/run/secrets/velum_master_key",
        **overrides,
    )


def test_reporter_thresholds_default_ok():
    settings = _settings()
    assert settings.reporter_review <= settings.reporter_accept


@pytest.mark.parametrize(
    "overrides",
    [
        # Odwrócone progi: niepewne dopasowanie odsłaniałoby twarz bez oznaczenia do przeglądu.
        {"reporter_accept": 0.30, "reporter_review": 0.45},
        {"reporter_accept": 1.5},
        {"reporter_review": -0.1},
    ],
)
def test_invalid_reporter_thresholds_rejected(overrides):
    with pytest.raises(ValidationError):
        _settings(**overrides)


def test_settings_voice_method_validated(monkeypatch):
    monkeypatch.setenv("VELUM_VOICE_METHOD", "pitch")
    with pytest.raises(ValidationError):
        _settings()


@pytest.mark.parametrize(
    "overrides", [{"voice_accept": 1.2}, {"voice_accept": -0.1}, {"asr_unsure": 1.5}]
)
def test_invalid_speech_thresholds_rejected(overrides):
    with pytest.raises(ValidationError):
        _settings(**overrides)


def test_audio_settings_from_environment(monkeypatch, tmp_path):
    monkeypatch.setenv("VELUM_WHISPER_MODEL", "small")
    monkeypatch.setenv("VELUM_VOICE_METHOD", "mcadams")
    monkeypatch.setenv("VELUM_VOICE_ACCEPT", "0.6")
    monkeypatch.setenv("VELUM_ASR_UNSURE", "0.2")

    audio = _settings(models_dir=tmp_path, device="cuda").audio_settings()

    assert (audio.models_dir, audio.device) == (tmp_path, "cuda")
    assert (audio.whisper_model, audio.voice_method) == ("small", "mcadams")
    assert (audio.voice_accept, audio.asr_unsure) == (0.6, 0.2)


def test_audio_settings_defaults_match_engine():
    from velum_engine.audio.settings import AudioSettings

    audio = _settings().audio_settings()
    engine = AudioSettings(models_dir=audio.models_dir)

    assert audio == engine
