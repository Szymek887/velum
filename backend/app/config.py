"""Konfiguracja aplikacji wczytywana ze zmiennych środowiskowych VELUM_*."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from velum_engine.audio.settings import AudioSettings
from velum_engine.vision.settings import VisionSettings


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="VELUM_")

    database_url: str
    redis_url: str
    # Plik z kluczem głównym (base64 z 32 bajtów), poza wolumenem danych (NF-10).
    master_key_file: Path
    # Katalog danych: sejf oryginałów i dane pośrednie zadań.
    data_dir: Path = Path("/data")
    # Adres, pod którym użytkownicy otwierają aplikację (ochrona przed CSRF).
    public_origin: str = "https://localhost"
    enable_docs: bool = False
    # Wysyłanie plików porcjami (WF-07): limit pliku, rozmiar porcji i liczba wysyłek
    # użytkownika, z których nie powstało jeszcze zadanie (także już sprawdzonych).
    max_upload_bytes: int = 32 * 1024**3
    upload_chunk_bytes: int = 8 * 1024**2
    max_open_uploads: int = 20
    # Ponawianie zadań przerwanych awarią workera (NF-19) i jakość kodowania wyniku.
    job_stale_s: int = 300
    job_max_attempts: int = 3
    # Po takim czasie oczekiwania zlecenie uznaje się za zagubione i wysyła ponownie.
    job_requeue_s: int = 3600
    encoder_preset: str = "fast"
    # Analiza obrazu (M4): katalog modeli, urządzenie, krok analizy klatek i progi
    # rozpoznania reportera (WF-14, NF-06).
    models_dir: Path = Path("/opt/velum/models")
    device: str = "cpu"
    vision_stride: int = 1
    reporter_accept: float = Field(0.45, ge=0, le=1)
    reporter_review: float = Field(0.30, ge=0, le=1)
    # Analiza mowy (M5): model Whispera, metoda zmiany głosu osób postronnych (WF-21), próg
    # podobieństwa głosu do profilu reportera (WF-19) i próg pewności, poniżej którego słowo
    # osoby postronnej jest wycinane jako niezrozumiałe. Próg diaryzacji decyduje, kiedy dwa
    # fragmenty mowy należą do różnych mówców.
    whisper_model: str = "large-v3-turbo"
    diarization_threshold: float = Field(0.5, ge=0, le=1)
    voice_method: Literal["knnvc", "mcadams"] = "knnvc"
    voice_accept: float = Field(0.50, ge=0, le=1)
    asr_unsure: float = Field(0.30, ge=0, le=1)

    @field_validator("upload_chunk_bytes")
    @classmethod
    def _chunk_aligned(cls, value: int) -> int:
        # Porcje szyfrowania mają 1 MiB, więc porcja wysyłki musi być ich wielokrotnością.
        if value <= 0 or value % (1024 * 1024):
            raise ValueError("Rozmiar porcji wysyłki musi być wielokrotnością 1 MiB")
        return value

    @field_validator("vision_stride")
    @classmethod
    def _stride_positive(cls, value: int) -> int:
        if value < 1:
            raise ValueError("Krok analizy klatek musi być dodatni")
        return value

    @model_validator(mode="after")
    def _thresholds_ordered(self) -> "Settings":
        # Odwrócone progi odsłaniałyby niepewne dopasowania bez oznaczenia do przeglądu.
        if self.reporter_review > self.reporter_accept:
            raise ValueError("Próg przeglądu reportera nie może być wyższy niż próg akceptacji")
        return self

    def vision_settings(self) -> VisionSettings:
        return VisionSettings(
            models_dir=self.models_dir,
            device=self.device,
            stride=self.vision_stride,
            reporter_accept=self.reporter_accept,
            reporter_review=self.reporter_review,
        )

    def audio_settings(self) -> AudioSettings:
        return AudioSettings(
            models_dir=self.models_dir,
            device=self.device,
            whisper_model=self.whisper_model,
            diarization_threshold=self.diarization_threshold,
            voice_method=self.voice_method,
            voice_accept=self.voice_accept,
            asr_unsure=self.asr_unsure,
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()
