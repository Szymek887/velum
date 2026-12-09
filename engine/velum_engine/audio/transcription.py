"""Transkrypcja tur z czasami słów i językiem segmentu (faster-whisper)."""

import numpy as np
from faster_whisper import WhisperModel

from velum_engine.audio.settings import SAMPLE_RATE, AudioSettings
from velum_engine.audio.signal import Turn
from velum_engine.contract import Language, Progress, SpeechSegment, Word
from velum_engine.models import whisper_dir

# Języki obsługiwane przez Velum; ``auto`` wybiera spośród nich.
SUPPORTED = (Language.PL, Language.EN)


def chunks(turns: list[Turn], max_ms: int) -> list[Turn]:
    """Tury dłuższe niż ``max_ms`` dzielone na równe części (bez przerw i nakładania)."""
    result: list[Turn] = []
    for turn in turns:
        length = turn.end_ms - turn.start_ms
        if length <= max_ms:
            result.append(turn)
            continue
        parts = -(-length // max_ms)
        for i in range(parts):
            start = turn.start_ms + length * i // parts
            end = turn.start_ms + length * (i + 1) // parts
            result.append(Turn(turn.speaker, start, end))
    return result


class Transcriber:
    def __init__(self, settings: AudioSettings, model: WhisperModel | None = None) -> None:
        self._settings = settings
        if model is None:
            directory = whisper_dir(settings.models_dir, settings.whisper_model)
            if not (directory / "model.bin").is_file():
                raise FileNotFoundError(
                    f"Brak modelu Whispera „{settings.whisper_model}” w {directory}. "
                    "Zbuduj obraz ponownie z tą samą wartością VELUM_WHISPER_MODEL "
                    "albo pobierz model poleceniem `python -m velum_engine.models fetch "
                    f"<katalog> --whisper {settings.whisper_model}`."
                )
        # Parametr ``model`` pozwala testom podstawić atrapę zamiast ładować wagi.
        self._model = model or WhisperModel(
            str(whisper_dir(settings.models_dir, settings.whisper_model)),
            device=settings.device,
            compute_type=settings.whisper_compute,
        )

    def transcribe(
        self, mono: np.ndarray, turns: list[Turn], language: Language, progress: Progress
    ) -> list[SpeechSegment]:
        """Segment każdego fragmentu tury z czasami słów w osi całego nagrania;
        ``is_reporter`` ustala analiza."""
        parts = chunks(turns, int(self._settings.chunk_s * 1000))
        segments: list[SpeechSegment] = []
        for done, part in enumerate(parts, 1):
            first = part.start_ms * SAMPLE_RATE // 1000
            last = part.end_ms * SAMPLE_RATE // 1000
            audio = np.ascontiguousarray(mono[first:last], np.float32)
            segments.append(self._transcribe_chunk(audio, part, language))
            progress(done / len(parts))
        return segments

    def _transcribe_chunk(
        self, audio: np.ndarray, part: Turn, language: Language
    ) -> SpeechSegment:
        """Segment fragmentu; bez rozpoznanych słów ma ``words = []`` (mowa niezrozumiała
        albo nie-mowa), bo render musi znać każdy przedział mówcy (WF-21)."""
        chunk_language = self._language_of(audio, language)
        generator, _ = self._model.transcribe(
            audio,
            language=chunk_language.value,
            word_timestamps=True,
            vad_filter=False,
            condition_on_previous_text=False,
            beam_size=5,
        )
        words: list[Word] = []
        for item in generator:  # generator jest leniwy: trzeba go zużyć w całości
            for raw in item.words or []:
                text = raw.word.strip()
                if not text:
                    continue
                start = min(part.start_ms + round(raw.start * 1000), part.end_ms)
                end = min(part.start_ms + round(raw.end * 1000), part.end_ms)
                words.append(
                    Word(
                        text=text,
                        start_ms=start,
                        end_ms=max(start, end),
                        probability=float(raw.probability),
                    )
                )
        return SpeechSegment(
            speaker=part.speaker,
            is_reporter=False,
            start_ms=part.start_ms,
            end_ms=part.end_ms,
            words=words,
            language=chunk_language,
        )

    def _language_of(self, audio: np.ndarray, language: Language) -> Language:
        if language is not Language.AUTO:
            return language
        _, _, probabilities = self._model.detect_language(audio)
        known = {code: p for code, p in probabilities if code in {lang.value for lang in SUPPORTED}}
        return Language(max(known, key=known.__getitem__)) if known else Language.PL
