import os
from pathlib import Path

import numpy as np
import pytest

REPO = Path(__file__).resolve().parents[2]

FETCH_HINT = "python -m velum_engine.models fetch .models --whisper tiny"
TEST_VOICES = "https://huggingface.co/rhasspy/piper-voices/resolve/main"
# Głos Piper -> ścieżka w repozytorium rhasspy/piper-voices.
VOICE_PATHS = {
    "pl_PL-gosia-medium": "pl/pl_PL/gosia/medium",
    "pl_PL-darkman-medium": "pl/pl_PL/darkman/medium",
    "en_US-lessac-medium": "en/en_US/lessac/medium",
    "en_US-ryan-medium": "en/en_US/ryan/medium",
}


def _models_dir() -> Path:
    return Path(os.environ.get("VELUM_MODELS_DIR", REPO / ".models"))


@pytest.fixture(scope="session")
def models_dir() -> Path:
    return _models_dir()


@pytest.fixture(scope="session")
def audio_models_dir() -> Path:
    """Katalog z modelami mowy; test jest pomijany, gdy ich brakuje (Whisper ``tiny``)."""
    from velum_engine.models import missing_speech

    absent = missing_speech(_models_dir(), whisper="tiny")
    if absent:
        pytest.skip(f"brak modeli mowy ({', '.join(absent)}): uruchom {FETCH_HINT}")
    return _models_dir()


def _voice_files(voice: str) -> tuple[Path, Path]:
    import urllib.request

    target = _models_dir() / "test-voices"
    target.mkdir(parents=True, exist_ok=True)
    base = f"{TEST_VOICES}/{VOICE_PATHS[voice]}/{voice}"
    files = []
    for suffix in (".onnx", ".onnx.json"):
        path = target / f"{voice}{suffix}"
        if not path.is_file():
            tmp = path.with_name(path.name + ".part")
            with urllib.request.urlopen(base + suffix, timeout=120) as r:  # noqa: S310
                tmp.write_bytes(r.read())
            tmp.replace(path)
        files.append(path)
    return files[0], files[1]


@pytest.fixture(scope="session")
def tts():
    """``tts(tekst, głos, *, length_scale=None, deterministic=False) -> np.ndarray``: mowa Piper,
    16 kHz mono float32 (tylko testy). ``length_scale`` > 1 spowalnia mowę (łatwiej o liczby),
    ``deterministic`` wyłącza szum syntezy.

    Głosy trafiają do ``.models/test-voices``. Bez Pipera, sieci i pobranych głosów test jest
    pomijany.
    """
    try:
        from piper_tts import PiperVoice, SynthesisConfig
    except ImportError as error:
        pytest.skip(f"brak pakietu piper-tts (synteza mowy do testów): {error}")

    from scipy.signal import resample_poly

    loaded = {}

    def synthesize(
        text: str, voice: str, *, length_scale: float | None = None, deterministic: bool = False
    ) -> np.ndarray:
        if voice not in VOICE_PATHS:
            raise ValueError(f"nieznany głos testowy: {voice}")
        if voice not in loaded:
            try:
                model, config = _voice_files(voice)
            except OSError as error:
                pytest.skip(f"brak głosu {voice} i dostępu do sieci: {error}")
            loaded[voice] = PiperVoice.load(model, config_path=config)
        piper_voice = loaded[voice]
        # Bez szumu synteza jest deterministyczna (testy na modelach dźwięku nie migają).
        noise = {"noise_scale": 0.0, "noise_w_scale": 0.0} if deterministic else {}
        syn_config = SynthesisConfig(length_scale=length_scale, **noise)
        chunks = [chunk.audio_float_array for chunk in piper_voice.synthesize(text, syn_config)]
        audio = np.concatenate(chunks).astype(np.float32)
        rate = piper_voice.config.sample_rate
        if rate != 16_000:
            audio = resample_poly(audio, 16_000, rate).astype(np.float32)
        return audio

    return synthesize


def pytest_collection_modifyitems(config, items):
    from velum_engine.models import missing_vision

    absent = missing_vision(_models_dir())
    if not absent:
        return
    skip = pytest.mark.skip(
        reason="brak modeli obrazu: uruchom python -m velum_engine.models fetch .models"
    )
    for item in items:
        # Testy mowy pomija fixture ``audio_models_dir``, a nie brak modeli obrazu.
        if "models" in item.keywords and "audio_models_dir" not in item.fixturenames:
            item.add_marker(skip)
