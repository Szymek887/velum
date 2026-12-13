"""Leniwe ładowanie modelu głosu w API profili (bez bazy danych)."""

import numpy as np
import pytest

import app.api.reporters as api


@pytest.fixture
def built(monkeypatch):
    calls: list[int] = []

    def build():
        calls.append(1)
        return lambda mono: (np.ones(192, np.float32), 30.0)

    monkeypatch.setattr(api, "_voice_embedder", build)
    return calls


def test_dependency_does_not_build_model(built):
    # Zależność trafia do każdego POST profilu, także bez próbki głosu: ECAPA (PyTorch)
    # nie może się ładować, dopóki próbki nie ma.
    api.get_voice_embedder()

    assert built == []


def test_model_built_on_first_sample(built):
    embed = api.get_voice_embedder()

    vector, speech_s = embed(np.zeros(16_000, np.float32))

    assert built == [1]
    assert vector.shape == (192,) and speech_s == 30.0
