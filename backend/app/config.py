"""Konfiguracja aplikacji wczytywana ze zmiennych środowiskowych VELUM_*."""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="VELUM_")

    database_url: str
    redis_url: str
    # Klucz AES-256 (base64 z 32 bajtów) do szyfrowania pól, np. sekretów TOTP.
    secret_key: str
    enable_docs: bool = False


@lru_cache
def get_settings() -> Settings:
    return Settings()
