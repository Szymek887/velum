import io
import os
import tarfile
import wave

import numpy as np
import pytest

from velum_engine.models import (
    fetch_speech,
    fetch_vision,
    knnvc_targets,
    librispeech_speakers,
    missing,
    missing_speech,
    missing_vision,
)


def test_missing_lists_absent_models(tmp_path):
    assert missing(tmp_path)


def test_missing_lists_speech_models(tmp_path):
    absent = missing(tmp_path, whisper="tiny")

    for name in ("whisper/tiny", "sherpa/segmentation", "sherpa/embedding", "ecapa", "knnvc"):
        assert name in absent
    assert set(missing(tmp_path, whisper="tiny")) == set(
        missing_vision(tmp_path) + missing_speech(tmp_path, whisper="tiny")
    )


@pytest.mark.models
def test_fetch_is_idempotent(models_dir):
    files = [p for p in models_dir.rglob("*") if p.is_file()]
    before = {p: p.stat().st_mtime_ns for p in files}

    fetch_vision(models_dir)

    assert {p: p.stat().st_mtime_ns for p in files} == before
    assert missing_vision(models_dir) == []


@pytest.mark.models
def test_fetch_speech_is_idempotent(audio_models_dir):
    files = [p for p in audio_models_dir.rglob("*") if p.is_file()]
    before = {p: p.stat().st_mtime_ns for p in files}

    fetch_speech(audio_models_dir, whisper="tiny")

    assert {p: p.stat().st_mtime_ns for p in files} == before
    assert missing_speech(audio_models_dir, whisper="tiny") == []


def _tar_of_recordings(layout: list[tuple[str, float]]) -> io.BytesIO:
    """Archiwum ``tar.gz`` z nagraniami (nazwy jak w LibriSpeech), każde z ciszą o danym czasie."""
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w:gz") as tar:
        for name, seconds in layout:
            buffer = io.BytesIO()
            with wave.open(buffer, "wb") as wav:
                wav.setnchannels(1)
                wav.setsampwidth(2)
                wav.setframerate(16_000)
                wav.writeframes(np.zeros(int(seconds * 16_000), np.int16).tobytes())
            info = tarfile.TarInfo(f"LibriSpeech/test-clean/{name}")
            info.size = buffer.getbuffer().nbytes
            tar.addfile(info, io.BytesIO(buffer.getvalue()))
    raw.seek(0)
    return raw


def test_librispeech_speakers_takes_first_speakers_up_to_duration():
    layout = [(f"{spk}/1/{spk}-1-{i:04d}.flac", 2.0) for spk in (11, 22, 33) for i in range(5)]

    speakers = librispeech_speakers(_tar_of_recordings(layout), count=2, seconds=5.0)

    assert list(speakers) == ["11", "22"]
    # 2 s na nagranie: trzy nagrania (6 s) przekraczają 5 s, czwartego już nie dołączamy
    assert [len(v) for v in speakers.values()] == [3, 3]
    assert all(wav.dtype == np.float32 for wavs in speakers.values() for wav in wavs)


def test_fetch_knnvc_saves_features_per_speaker(tmp_path, monkeypatch):
    import torch

    from velum_engine import models

    class FakeKnnVc:
        def get_matching_set(self, wavs):
            return torch.zeros(len(wavs), 1024)

    monkeypatch.setenv("TORCH_HOME", "")
    monkeypatch.setattr(torch.hub, "_hub_dir", None)
    monkeypatch.setattr(models, "KNNVC_TARGET_COUNT", 2)
    seen = []

    def load(*args, **kwargs):
        seen.append(torch.hub.get_dir())
        return FakeKnnVc()

    monkeypatch.setattr(torch.hub, "load", load)
    monkeypatch.setattr(
        models,
        "librispeech_speakers",
        lambda stream, count, seconds: {"11": [np.zeros(16_000, np.float32)], "22": [np.zeros(1)]},
    )
    monkeypatch.setattr(models.urllib.request, "urlopen", lambda *a, **k: io.BytesIO(b""))

    models._fetch_knnvc(tmp_path)

    assert [p.name for p in knnvc_targets(tmp_path)] == ["11.pt", "22.pt"]
    assert not list((tmp_path / "knnvc" / "targets").glob("*.part"))
    # pobieranie używa katalogu modeli, ale nie zostawia zmienionego stanu ``torch.hub``
    assert seen == [str(tmp_path / "torch" / "hub")]
    assert torch.hub._hub_dir is None
    assert os.environ["TORCH_HOME"] == ""


def test_torch_hub_dir_restores_previous(tmp_path, monkeypatch):
    import torch

    from velum_engine.models import torch_hub_dir

    monkeypatch.setattr(torch.hub, "_hub_dir", "poprzedni")

    with pytest.raises(RuntimeError), torch_hub_dir(tmp_path):
        assert torch.hub.get_dir() == str(tmp_path / "torch" / "hub")
        raise RuntimeError

    assert torch.hub.get_dir() == "poprzedni"
