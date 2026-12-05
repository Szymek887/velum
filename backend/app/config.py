"""Konfiguracja aplikacji wczytywana ze zmiennych środowiskowych VELUM_*."""

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="VELUM_")

    database_url: str
    redis_url: str
    # Klucz AES-256 (base64 z 32 bajtów) do szyfrowania pól, np. sekretów TOTP.
    secret_key: str
    # Plik z kluczem głównym (base64 z 32 bajtów), poza wolumenem danych (NF-10).
    master_key_file: Path
    # Katalog danych: sejf oryginałów i dane pośrednie zadań.
    data_dir: Path = Path("/data")
    # Adres, pod którym użytkownicy otwierają aplikację (ochrona przed CSRF).
    public_origin: str = "https://localhost"
    enable_docs: bool = False


@lru_cache
def get_settings() -> Settings:
    return Settings()
