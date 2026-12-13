"""Analiza mowy i render dźwięku na prawdziwych modelach (Whisper ``tiny``, sherpa-onnx, ECAPA,
kNN-VC). Mowę syntetyzuje Piper, a materiał (MP3/MP4) powstaje z klipów z przerwami, więc
znamy przedziały każdej wypowiedzi."""

import io
import re
import time
from fractions import Fraction
from pathlib import Path

import av
import cv2
import numpy as np
import pytest
from scipy.signal import resample_poly

from tests.assets import group_photo
from velum_engine.audio.analyzer import SpeechAnalyzer
from velum_engine.audio.conversion import make_converter
from velum_engine.audio.redaction import redacted_spans
from velum_engine.audio.settings import SAMPLE_RATE, AudioSettings
from velum_engine.audio.signal import load_mono
from velum_engine.audio.voice import VoiceEmbedder
from velum_engine.contract import (
    AudioRedaction,
    Category,
    JobConfig,
    Language,
    MaskStyle,
    ReporterProfile,
)
from velum_engine.media import probe
from velum_engine.models import whisper_dir
from velum_engine.pipeline import analyze, render
from velum_engine.vision.analyzer import VisionAnalyzer
from velum_engine.vision.settings import VisionSettings

pytestmark = pytest.mark.models

REPORTER, GUEST, GUEST_EN = "pl_PL-gosia-medium", "pl_PL-darkman-medium", "en_US-lessac-medium"
GAP_S = 0.7
# Wolniejsza mowa (Piper ``length_scale``) dla liczb i nazw własnych w T-10.
SLOW = 1.3
# Czasy analizy i renderu na CPU (do „Realizacji”), wypisywane na końcu modułu.
TIMINGS: dict[str, tuple[float, float]] = {}


@pytest.fixture(scope="module")
def tts(tts):
    """Synteza bez szumu: te same klipy w każdym przebiegu, więc wynik ASR i progi są stabilne."""
    return lambda text, voice, **kwargs: tts(text, voice, deterministic=True, **kwargs)


@pytest.fixture(scope="module")
def settings(audio_models_dir) -> AudioSettings:
    return AudioSettings(models_dir=audio_models_dir, whisper_model="tiny", voice_method="knnvc")


@pytest.fixture(scope="module")
def speech(settings) -> SpeechAnalyzer:
    return SpeechAnalyzer(settings)


@pytest.fixture(scope="module")
def embedder(settings) -> VoiceEmbedder:
    return VoiceEmbedder(settings)


@pytest.fixture(scope="module")
def converter(settings):
    return make_converter(settings)


def _whisper(settings: AudioSettings):
    from faster_whisper import WhisperModel

    return WhisperModel(
        str(whisper_dir(settings.models_dir, settings.whisper_model)),
        device="cpu",
        compute_type="int8",
    )


@pytest.fixture(scope="module")
def whisper(settings):
    return _whisper(settings)


@pytest.fixture(scope="module")
def small_settings(audio_models_dir) -> AudioSettings:
    """Whisper ``small`` tylko dla T-10: ``tiny`` i ``base`` myli polskie adresy i numery w
    mowie, więc test danych osobowych byłby losowy (Piper nie jest deterministyczny)."""
    from velum_engine.models import missing_speech

    if missing_speech(audio_models_dir, whisper="small"):
        pytest.skip(
            "brak Whispera small: python -m velum_engine.models fetch .models --whisper small"
        )
    return AudioSettings(models_dir=audio_models_dir, whisper_model="small", voice_method="knnvc")


@pytest.fixture(scope="module", autouse=True)
def _timings():
    yield
    print("\nCZASY (analiza s, render s):")  # noqa: T201
    for name, (analysis, rendering) in TIMINGS.items():
        print(f"  {name}: analiza {analysis:.1f}, render {rendering:.1f}")  # noqa: T201


def _compose(
    clips: list[tuple[str, np.ndarray]], gap_s: float = GAP_S
) -> tuple[np.ndarray, dict[str, list[tuple[int, int]]]]:
    """Skleja klipy z przerwami; zwraca dźwięk i przedziały (ms) klipów pod ich etykietami."""
    gap = np.zeros(int(gap_s * SAMPLE_RATE), np.float32)
    parts, spans, cursor = [gap], {}, len(gap)
    for label, clip in clips:
        start = cursor * 1000 // SAMPLE_RATE
        spans.setdefault(label, []).append((start, (cursor + len(clip)) * 1000 // SAMPLE_RATE))
        parts += [clip, gap]
        cursor += len(clip) + len(gap)
    return np.concatenate(parts).astype(np.float32), spans


def _mux(
    mono16k: np.ndarray, fmt: str, *, image: np.ndarray | None = None, fps: int = 5
) -> io.BytesIO:
    """MP3 albo MP4 (H.264 + AAC, ze stałym obrazem ``image`` RGB) z mową ``mono16k``."""
    rate, codec = (44_100, "libmp3lame") if fmt == "mp3" else (48_000, "aac")
    audio = resample_poly(mono16k, rate, SAMPLE_RATE).astype(np.float32)
    dst = io.BytesIO()
    with av.open(dst, "w", format=fmt) as out:
        video = None
        if image is not None:
            video = out.add_stream("libx264", rate=fps)
            video.height, video.width = image.shape[:2]
            video.pix_fmt = "yuv420p"
        sound = out.add_stream(codec, rate=rate)
        sound.layout = "mono"
        if video is not None:
            for i in range(int(len(mono16k) / SAMPLE_RATE * fps) + 1):
                frame = av.VideoFrame.from_ndarray(image, format="rgb24")
                frame.pts = i
                frame.time_base = Fraction(1, fps)
                out.mux(video.encode(frame.reformat(format="yuv420p")))
            out.mux(video.encode())
        for t in range(0, len(audio), 1024):
            chunk = audio[t : t + 1024][None]
            frame = av.AudioFrame.from_ndarray(chunk, format="fltp", layout="mono")
            frame.sample_rate, frame.pts = rate, t
            out.mux(sound.encode(frame))
        out.mux(sound.encode())
    dst.seek(0)
    return dst


def _say(tts, voice: str, *sentences: str) -> np.ndarray:
    """Wypowiedź z kilku zdań z krótkimi pauzami (dłuższy klip daje pewniejszy wektor)."""
    pause = np.zeros(SAMPLE_RATE // 2, np.float32)
    parts = [part for text in sentences for part in (tts(text, voice), pause)]
    return np.concatenate(parts[:-1])


def _voice_sample(tts, voice: str, sentences: list[str]) -> np.ndarray:
    """Próbka głosu: kolejne zdania sklejone z krótkimi przerwami."""
    return _compose([("x", tts(text, voice)) for text in sentences])[0]


PROFILE_SENTENCES = [
    "Witam państwa serdecznie w naszym dzisiejszym wydaniu wiadomości z kraju i ze świata.",
    "Najpierw przyjrzymy się sytuacji na drogach w centrum miasta w godzinach porannego szczytu.",
    "Następnie porozmawiamy z mieszkańcami o planowanych zmianach w rozkładzie komunikacji.",
    "Pogoda na najbliższe dni będzie zmienna, miejscami możliwe są przelotne opady deszczu.",
    "Na koniec wspomnimy o wydarzeniach kulturalnych, które odbędą się w nadchodzący weekend.",
    "Dziękujemy, że jesteście z nami, i zapraszamy do obejrzenia kolejnych materiałów.",
]


@pytest.fixture(scope="module")
def reporter_profile(tts, embedder) -> ReporterProfile:
    """Profil reportera: ~30 s innych zdań tym samym głosem (wektor ECAPA, twarz zerowa)."""
    sample = _voice_sample(tts, REPORTER, PROFILE_SENTENCES)
    assert len(sample) / SAMPLE_RATE >= 25
    vector, seconds = embedder.embed_sample(sample)
    assert seconds >= 20
    return ReporterProfile(1, np.zeros((1, 512), np.float32), voice=vector)


def _config(*categories: Category, language=Language.PL, reporters=()) -> JobConfig:
    return JobConfig(
        categories=frozenset(categories),
        text_strict_mode=False,
        language=language,
        reporter_ids=tuple(r.id for r in reporters),
        mask_style=MaskStyle.WYPELNIENIE,
        audio_redaction=AudioRedaction.BIP,
        reporters=tuple(reporters),
    )


def _run(name, src, config, tmp_path, speech, settings, converter, *, video=None):
    """Analiza i render jak w zadaniu; zapisuje czasy. Zwraca (wynik, ścieżka wyniku)."""
    info = probe(src)
    t0 = time.perf_counter()
    result = analyze(src, info, config, video=video, audio=speech, progress=lambda v: None)
    t1 = time.perf_counter()
    dst = tmp_path / f"out_{name}.{info.container.value}"
    render(
        src,
        info,
        result.tracks,
        config.mask_style,
        dst,
        preset="ultrafast",
        progress=lambda v: None,
        segments=result.segments,
        audio_redaction=config.audio_redaction,
        voice=lambda: converter,
        audio_settings=settings,
    )
    TIMINGS[name] = (t1 - t0, time.perf_counter() - t1)
    return result, dst


def _mono(path: Path) -> np.ndarray:
    with path.open("rb") as f:
        return load_mono(f)


def _similarity(embedder, mono, spans, reference) -> float:
    """Podobieństwo ECAPA mowy z ``spans`` (ms, z marginesem na granice) do wektora."""
    inner = [(s + 150, e - 150) for s, e in spans]
    vector = embedder.embed(mono, inner)
    assert vector is not None, "fragment krótszy niż 1,5 s"
    return float(reference @ vector)


def _dominant_hz(x: np.ndarray) -> float:
    spectrum = np.abs(np.fft.rfft(x * np.hanning(len(x))))
    return float(np.fft.rfftfreq(len(x), 1 / SAMPLE_RATE)[spectrum.argmax()])


def _text(whisper, mono: np.ndarray, language: str | None) -> str:
    segments, _ = whisper.transcribe(mono, language=language, beam_size=5)
    return " ".join(s.text for s in segments).lower()


def _segment_at(result, span) -> str | None:
    """Segment o największym udziale w przedziale ``span`` (ms)."""
    best, best_overlap = None, 0
    for s in result.segments:
        overlap = min(s.end_ms, span[1]) - max(s.start_ms, span[0])
        if overlap > best_overlap:
            best, best_overlap = s, overlap
    return best


def test_t23_mp3_reporter_and_two_speakers(
    tts, speech, embedder, converter, settings, reporter_profile, tmp_path
):
    # T-23: MP3 z reporterem i dwoma rozmówcami; głos reportera zostaje, rozmówców się zmienia.
    reporter_clips = [
        "Jesteśmy na miejscu wydarzenia i za chwilę porozmawiamy z naszymi gośćmi.",
        "Dziękuję za te słowa, a teraz poproszę o opinię drugiego z naszych rozmówców.",
        "Bardzo dziękuję państwu za rozmowę i wracamy do studia.",
    ]
    clips = [
        ("reporter", tts(reporter_clips[0], REPORTER)),
        (
            "a",
            _say(
                tts,
                GUEST,
                "Uważam, że ta inwestycja jest bardzo potrzebna dla całej okolicy.",
                "Od lat czekamy na nią i wszyscy sąsiedzi się z tego bardzo cieszą.",
            ),
        ),
        ("reporter", tts(reporter_clips[1], REPORTER)),
        (
            "b",
            _say(
                tts,
                GUEST_EN,
                "I think the new bridge will make our daily commute much easier.",
                "Honestly, we have waited for it for more than ten years, and the whole "
                "neighbourhood is happy.",
            ),
        ),
        ("reporter", tts(reporter_clips[2], REPORTER)),
    ]
    mono, spans = _compose(clips)
    src = _mux(mono, "mp3")
    config = _config(Category.GLOS, language=Language.AUTO, reporters=[reporter_profile])

    result, dst = _run("t23", src, config, tmp_path, speech, settings, converter)

    # Analiza rozpoznała reportera po próbce głosu, a rozmówców jako osoby postronne.
    for start, end in spans["reporter"]:
        segment = _segment_at(result, (start, end))
        assert segment is not None and segment.is_reporter, (start, end)
    for label in ("a", "b"):
        segment = _segment_at(result, spans[label][0])
        assert segment is not None and not segment.is_reporter, label

    out = _mono(dst)
    assert abs(len(out) - len(mono)) < SAMPLE_RATE // 2
    assert _similarity(embedder, out, spans["reporter"], reporter_profile.voice) >= (
        settings.voice_accept
    )
    for label in ("a", "b"):
        original = embedder.embed(mono, [(s + 150, e - 150) for s, e in spans[label]])
        assert original is not None
        similarity = _similarity(embedder, out, spans[label], original)
        print(f"T-23 rozmówca {label}: podobieństwo do oryginału {similarity:.2f}")  # noqa: T201
        assert similarity < settings.voice_accept, label


def _redacted(result) -> list[tuple[int, int]]:
    return redacted_spans(result.segments, AudioSettings(models_dir=Path(".")).redaction_pad_ms)


def _covered(span: tuple[int, int], cuts: list[tuple[int, int]]) -> float:
    """Udział przedziału ``span`` pokryty przez wycięte przedziały."""
    total = sum(max(0, min(span[1], e) - max(span[0], s)) for s, e in cuts)
    return total / (span[1] - span[0])


def _active(mono: np.ndarray, span: tuple[int, int], floor_db: float = -30) -> tuple[int, int]:
    """Część przedziału ``span`` (ms) z energią mowy: bez ciszy na brzegach klipu Pipera.
    Ramki 10 ms powyżej ``floor_db`` względem szczytu przedziału."""
    frame = SAMPLE_RATE // 100
    clip = mono[span[0] * SAMPLE_RATE // 1000 : span[1] * SAMPLE_RATE // 1000]
    count = len(clip) // frame
    rms = np.sqrt((clip[: count * frame].reshape(count, frame) ** 2).mean(axis=1)) + 1e-9
    loud = np.flatnonzero(20 * np.log10(rms / rms.max()) > floor_db)
    return span[0] + int(loud[0]) * 10, span[0] + (int(loud[-1]) + 1) * 10


def _assert_entity(result, mono, span, types: set[str], label: str, minimum: float = 0.9) -> None:
    """Słowa mowy w aktywnej części ``span`` mają typ danych osobowych ``types``, a ich wycięcie
    pokrywa co najmniej ``minimum`` tej części."""
    start, end = _active(mono, span)
    words = [
        w for s in result.segments for w in s.words if start <= (w.start_ms + w.end_ms) / 2 <= end
    ]
    spoken = [(w.text, w.pii_type, w.start_ms, w.end_ms) for w in words]
    print(f"{label}: słowa {spoken}, aktywne {(start, end)}")  # noqa: T201
    print(f"{label}: cięcia {_redacted(result)}")  # noqa: T201
    assert words, label
    assert {w.pii_type for w in words} <= types and all(w.redacted for w in words), label
    covered = _covered((start, end), _redacted(result))
    print(f"{label}: pokrycie aktywnej mowy {covered:.2f}")  # noqa: T201
    assert covered >= minimum, label


def _assert_beeped(out: np.ndarray, cuts: list[tuple[int, int]]) -> None:
    """W każdym wyciętym przedziale (poza krawędziami) dominuje bip 1 kHz."""
    assert cuts
    for start, end in cuts:
        inner = out[(start + 30) * SAMPLE_RATE // 1000 : (end - 30) * SAMPLE_RATE // 1000]
        if len(inner) >= 400:
            assert _dominant_hz(inner) == pytest.approx(1000, abs=40), (start, end)


def test_t10_spoken_pii_cut(tts, small_settings, converter, tmp_path):
    # T-10: rozmówca podaje imię, nazwisko, adres i telefon; słowa są wycinane bipem.
    settings, speech, whisper = (
        small_settings,
        SpeechAnalyzer(small_settings),
        _whisper(small_settings),
    )
    clips = [
        ("intro", tts("Dzień dobry, nazywam się", GUEST)),
        ("name", tts("Jan Kowalski", GUEST, length_scale=SLOW)),
        ("intro", tts("a mój adres to", GUEST)),
        # Dane osobowe to sama ulica z numerem; miasto to osobny klip.
        ("address", tts("ulica Mickiewicza 15", GUEST, length_scale=SLOW)),
        ("city", tts("w Krakowie", GUEST)),
        ("intro", tts("a mój numer telefonu to", GUEST)),
        (
            "phone",
            tts(
                "sześćset dwanaście, trzysta czterdzieści pięć, sześćset siedemdziesiąt osiem",
                GUEST,
            ),
        ),
    ]
    mono, spans = _compose(clips, gap_s=0.15)
    src = _mux(mono, "mp3")

    result, dst = _run("t10", src, _config(Category.GLOS), tmp_path, speech, settings, converter)

    original = _text(whisper, mono, "pl")
    print("T-10 transkrypcja oryginału:", original)  # noqa: T201
    assert "kowalski" in original  # Whisper rozumie nazwisko, więc test nie jest pusty
    _assert_entity(result, mono, spans["name"][0], {"imie_nazwisko"}, "T-10 imię i nazwisko")
    _assert_entity(result, mono, spans["address"][0], {"adres"}, "T-10 adres")
    _assert_entity(result, mono, spans["phone"][0], {"telefon"}, "T-10 telefon")
    out = _mono(dst)
    _assert_beeped(out, _redacted(result))
    transcript = _text(whisper, out, "pl")
    print("T-10 transkrypcja wyniku:", transcript)  # noqa: T201
    for secret in ("jan", "kowalski", "mickiewicz", "345", "678"):
        assert secret not in transcript, secret
    assert not re.search(r"\d{9}", transcript.replace(" ", ""))


def test_language_switch_auto(tts, small_settings, converter, tmp_path):
    # Pytanie po polsku, odpowiedź po angielsku, ``language=auto``: język ustalany na segment.
    # Whisper ``small``: ``tiny`` gubi „at” w podyktowanym adresie e-mail.
    settings, speech, whisper = (
        small_settings,
        SpeechAnalyzer(small_settings),
        _whisper(small_settings),
    )
    email = tts("john dot smith at example dot com", GUEST_EN)
    clips = [
        (
            "question",
            tts("Czy może pan podać swój adres e-mail do kontaktu w tej sprawie?", REPORTER),
        ),
        ("answer", tts("Sure, of course, my email address is", GUEST_EN)),
        ("email", email),
        ("thanks", tts("And thank you very much for asking me about it today.", GUEST_EN)),
    ]
    mono, spans = _compose(clips)
    src = _mux(mono, "mp3")
    config = _config(Category.GLOS, language=Language.AUTO)

    result, dst = _run("language", src, config, tmp_path, speech, settings, converter)

    languages = {s.language for s in result.segments}
    assert languages == {Language.PL, Language.EN}
    question, *_ = (s for s in result.segments if s.start_ms < spans["question"][0][1])
    assert question.language == Language.PL
    english = [s for s in result.segments if s.language == Language.EN]
    assert english and all(s.start_ms >= spans["answer"][0][0] - 500 for s in english)
    assert not any(s.is_reporter for s in result.segments)
    _assert_entity(result, mono, spans["email"][0], {"email"}, "adres e-mail")
    out = _mono(dst)
    _assert_beeped(out, _redacted(result))
    assert "example" not in _text(whisper, out, "en")


@pytest.fixture(scope="module")
def guest_face() -> np.ndarray:
    """Obraz RGB (zdjęcie z M4 pomniejszone do 640x442): rozmówcy w kadrze, reporter poza nim.
    Przycięte zdjęcie z jedną twarzą nie jest wykrywane, całe zdjęcie tak."""
    photo = cv2.resize(group_photo(), (640, 442), interpolation=cv2.INTER_AREA)
    return cv2.cvtColor(photo, cv2.COLOR_BGR2RGB)


def _guest_and_reporter(tts):
    clips = [
        (
            "guest",
            _say(
                tts,
                GUEST,
                "Uważam, że ta inwestycja jest bardzo potrzebna dla okolicy.",
                "Od lat czekamy na nią i wszyscy sąsiedzi się z tego bardzo cieszą.",
            ),
        ),
        (
            "reporter",
            _say(
                tts,
                REPORTER,
                "Dziękuję za te słowa i przechodzimy do kolejnego pytania.",
                "Co zdaniem pana zmieni się dla mieszkańców w najbliższych miesiącach?",
            ),
        ),
        (
            "guest",
            _say(
                tts,
                GUEST,
                "Przede wszystkim ulice będą spokojniejsze i bezpieczniejsze.",
                "Dzieci wreszcie będą mogły bezpiecznie wracać ze szkoły do domu.",
            ),
        ),
    ]
    return _compose(clips)


def test_t24_offscreen_reporter_video(
    tts, speech, embedder, converter, settings, reporter_profile, guest_face, models_dir, tmp_path
):
    # T-24: MP4 z twarzą rozmówcy w kadrze i głosem reportera spoza kadru: reporter rozpoznany
    # po próbce głosu, jego głos zostaje bez zmian, głos rozmówcy i twarz są zmienione.
    mono, spans = _guest_and_reporter(tts)
    src = _mux(mono, "mp4", image=guest_face, fps=2)
    config = _config(Category.GLOS, Category.TWARZE, reporters=[reporter_profile])

    result, dst = _run(
        "t24",
        src,
        config,
        tmp_path,
        speech,
        settings,
        converter,
        video=VisionAnalyzer(VisionSettings(models_dir=models_dir)),
    )

    assert result.tracks and not any(t.is_reporter for t in result.tracks)  # twarz rozmówcy
    ((start, end),) = spans["reporter"]
    reporter = _segment_at(result, (start, end))
    assert reporter is not None and reporter.is_reporter
    for span in spans["guest"]:
        segment = _segment_at(result, span)
        assert segment is not None and not segment.is_reporter

    out = _mono(dst)
    assert abs(len(out) - len(mono)) < SAMPLE_RATE // 2
    similarity = _similarity(embedder, out, spans["reporter"], reporter_profile.voice)
    print(f"T-24 reporter: podobieństwo do profilu po renderze {similarity:.2f}")  # noqa: T201
    assert similarity >= settings.voice_accept
    # Głos reportera nietknięty: przebieg zgodny z oryginałem (poza kodekiem AAC).
    a = mono[(start + 200) * SAMPLE_RATE // 1000 : (end - 200) * SAMPLE_RATE // 1000]
    b = out[(start + 200) * SAMPLE_RATE // 1000 : (end - 200) * SAMPLE_RATE // 1000]
    n = min(len(a), len(b))
    corr = float(np.corrcoef(a[:n], b[:n])[0, 1])
    print(f"T-24 reporter: korelacja przebiegu {corr:.3f}")  # noqa: T201
    assert corr > 0.9
    guest = embedder.embed(mono, [(s + 150, e - 150) for s, e in spans["guest"]])
    assert guest is not None
    guest_similarity = _similarity(embedder, out, spans["guest"], guest)
    print(f"T-24 rozmówca: podobieństwo do oryginału {guest_similarity:.2f}")  # noqa: T201
    assert guest_similarity < settings.voice_accept


def test_t04_voice_only(tts, speech, embedder, converter, settings, guest_face, tmp_path):
    # T-04: MP4 tylko z kategorią Głos: bez ścieżek obrazu, głos rozmówcy zmieniony.
    mono, spans = _guest_and_reporter(tts)
    spans = {"guest": spans["guest"] + spans["reporter"]}  # wszyscy mówią jako osoby postronne
    src = _mux(mono, "mp4", image=guest_face, fps=2)

    result, dst = _run("t04", src, _config(Category.GLOS), tmp_path, speech, settings, converter)

    assert result.tracks == []
    assert result.segments and not any(s.is_reporter for s in result.segments)
    out = _mono(dst)
    for span in spans["guest"]:
        original = embedder.embed(mono, [(span[0] + 150, span[1] - 150)])
        assert original is not None
        similarity = _similarity(embedder, out, [span], original)
        print(f"T-04 {span}: podobieństwo do oryginału {similarity:.2f}")  # noqa: T201
        assert similarity < settings.voice_accept, span
    with av.open(str(dst)) as container:
        assert sorted(s.type for s in container.streams) == ["audio", "video"]
