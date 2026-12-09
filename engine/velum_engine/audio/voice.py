"""Wektory głosu mówcy (SpeechBrain ECAPA-TDNN, 192 wymiary) do rozpoznania reportera."""

import numpy as np

from velum_engine.audio.settings import SAMPLE_RATE, AudioSettings
from velum_engine.audio.signal import speech_spans
from velum_engine.models import ecapa_dir

VOICE_DIM = 192
# Fragmenty krótsze niż MIN_S są pomijane (wektor z krótkiej mowy jest niewiarygodny), dłuższe
# niż MAX_S dzielone; do wektora trafia najwyżej MAX_CHUNKS najdłuższych fragmentów.
MIN_S = 1.5
MAX_S = 10.0
MAX_CHUNKS = 20


def _chunks(spans: list[tuple[int, int]]) -> list[tuple[int, int]]:
    """Przedziały mowy (ms) podzielone na fragmenty ``MIN_S``-``MAX_S`` s, najdłuższe najpierw."""
    min_ms, max_ms = int(MIN_S * 1000), int(MAX_S * 1000)
    found: list[tuple[int, int]] = []
    for start, end in spans:
        length = end - start
        if length < min_ms:
            continue
        # Równe części, żeby ostatni fragment nie wyszedł krótszy niż ``MIN_S``.
        parts = -(-length // max_ms)
        for i in range(parts):
            found.append((start + length * i // parts, start + length * (i + 1) // parts))
    found.sort(key=lambda span: span[0] - span[1])
    return found[:MAX_CHUNKS]


class VoiceEmbedder:
    def __init__(self, settings: AudioSettings) -> None:
        import torch
        from hyperpyyaml import load_hyperpyyaml
        from speechbrain.inference.speaker import EncoderClassifier
        from speechbrain.utils.checkpoints import DEFAULT_LOAD_HOOKS, get_default_hook

        directory = ecapa_dir(settings.models_dir)
        with open(directory / "hyperparams.yaml", encoding="utf-8") as stream:
            hparams = load_hyperpyyaml(stream)
        # Do wektorów głosu wystarczą dwa pliki wag (``ECAPA_FILES``). Zwykłe ``from_hparams``
        # zażądałoby jeszcze ``classifier.ckpt`` i ``label_encoder.txt`` (klasyfikacja mówców
        # VoxCeleb), a przy braku plików sięgnęłoby do sieci i na Windows tworzyło dowiązania
        # symboliczne; wagi wczytujemy więc wprost z dysku.
        for name in ("embedding_model", "mean_var_norm_emb"):
            module = hparams[name]
            hook = get_default_hook(module, DEFAULT_LOAD_HOOKS)
            hook(module, str(directory / f"{name}.ckpt"), settings.device)
        self._classifier = EncoderClassifier(
            modules=hparams["modules"], hparams=hparams, run_opts={"device": settings.device}
        )
        self._torch = torch

    def _embed_chunks(self, mono: np.ndarray, chunks: list[tuple[int, int]]) -> np.ndarray:
        torch = self._torch
        vectors = []
        for start, end in chunks:
            part = mono[start * SAMPLE_RATE // 1000 : end * SAMPLE_RATE // 1000]
            signal = torch.from_numpy(np.ascontiguousarray(part, np.float32)).unsqueeze(0)
            with torch.no_grad():
                vector = self._classifier.encode_batch(signal)
            vectors.append(vector.reshape(-1).cpu().numpy())
        mean = np.mean(vectors, axis=0)
        return (mean / np.linalg.norm(mean)).astype(np.float32)

    def embed(self, mono: np.ndarray, spans: list[tuple[int, int]]) -> np.ndarray | None:
        """Znormalizowany wektor ``(192,)`` z przedziałów mowy ``spans`` (ms); ``None``, gdy
        żaden fragment nie ma co najmniej 1,5 s."""
        chunks = _chunks(spans)
        if not chunks:
            return None
        return self._embed_chunks(mono, chunks)

    def embed_sample(self, mono: np.ndarray) -> tuple[np.ndarray, float]:
        """Wektor próbki głosu (profil reportera) i sekundy mowy według VAD.

        Zgłasza ``ValueError``, gdy w próbce nie ma fragmentu mowy dłuższego niż 1,5 s."""
        spans = speech_spans(mono, SAMPLE_RATE)
        seconds = sum(end - start for start, end in spans) / 1000
        vector = self.embed(mono, spans)
        if vector is None:
            raise ValueError("próbka głosu nie zawiera fragmentu mowy dłuższego niż 1,5 s")
        return vector, seconds
