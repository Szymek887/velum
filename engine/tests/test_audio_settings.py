from pathlib import Path

from velum_engine.audio.settings import SAMPLE_RATE, AudioSettings


def test_audio_settings_defaults():
    s = AudioSettings(models_dir=Path("m"))

    assert SAMPLE_RATE == 16_000
    assert s.device == "cpu"
    assert (s.whisper_model, s.whisper_compute, s.chunk_s) == ("large-v3-turbo", "int8", 30.0)
    assert s.diarization_threshold == 0.5
    assert s.voice_accept == 0.50
    assert s.face_share == 0.80
    assert s.asr_unsure == 0.30
    assert s.voice_method == "knnvc"
    assert s.redaction_pad_ms == 40
    assert (s.beep_hz, s.beep_dbfs, s.crossfade_ms) == (1000.0, -12.0, 20)
