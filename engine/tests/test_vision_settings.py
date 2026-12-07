from pathlib import Path

from velum_engine.vision.settings import VisionSettings, providers


def test_vision_settings_defaults():
    s = VisionSettings(models_dir=Path("m"))
    assert (s.device, s.stride, s.face_det_size, s.face_threshold) == ("cpu", 1, 1920, 0.5)
    assert (s.plate_threshold, s.text_threshold) == (0.25, 0.5)
    assert (s.reporter_accept, s.reporter_review, s.reporter_samples) == (0.45, 0.30, 10)


def test_providers_fall_back_to_cpu():
    assert providers("cpu") == ["CPUExecutionProvider"]
    # Na maszynie bez CUDA (CI i komputery zespołu) zostaje CPU.
    assert providers("cuda") == ["CPUExecutionProvider"]
