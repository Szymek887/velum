"""Konfiguracja aplikacji wczytywana ze zmiennych środowiskowych VELUM_*."""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="VELUM_")

    database_url: str
    redis_url: str


@lru_cache
def get_settings() -> Settings:
    return Settings()
