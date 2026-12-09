import cv2
import numpy as np
import pytest

from tests.assets import group_photo
from velum_engine.contract import ReporterProfile
from velum_engine.vision.reporters import match

ACCEPT, REVIEW = 0.45, 0.30


def _unit(v) -> np.ndarray:
    v = np.asarray(v, np.float32)
    return v / np.linalg.norm(v)


def _with_similarity(base: np.ndarray, similarity: float) -> np.ndarray:
    """Wektor jednostkowy o zadanym cosinusie względem ``base``."""
    other = np.zeros_like(base)
    other[np.argmin(np.abs(base))] = 1.0
    other = _unit(other - (other @ base) * base)
    return _unit(similarity * base + np.sqrt(1 - similarity**2) * other)


BASE = _unit(np.arange(1, 513))


def _profile(pid: int, *vectors) -> ReporterProfile:
    return ReporterProfile(pid, np.stack(vectors))


def _match(samples, profiles):
    return match(samples, profiles, accept=ACCEPT, review=REVIEW)


def test_reporter_matched_above_accept():
    m = _match([_with_similarity(BASE, 0.7)] * 3, [_profile(1, BASE)])
    assert (m.is_reporter, m.needs_review) == (True, False)
    assert m.similarity == pytest.approx(0.7, abs=1e-4)


def test_uncertain_match_needs_review():
    m = _match([_with_similarity(BASE, 0.40)], [_profile(1, BASE)])
    assert (m.is_reporter, m.needs_review) == (False, True)


def test_stranger_not_flagged():
    m = _match([_with_similarity(BASE, 0.10)], [_profile(1, BASE)])
    assert (m.is_reporter, m.needs_review) == (False, False)


def test_any_of_several_reporters_matches():
    other = _with_similarity(BASE, 0.0)
    m = _match([_with_similarity(other, 0.8)], [_profile(1, BASE), _profile(2, other)])
    assert m.is_reporter


def test_closest_profile_photo_counts():
    m = _match([BASE], [_profile(1, _with_similarity(BASE, 0.0), BASE)])
    assert m.is_reporter


def test_no_profiles_means_no_reporter():
    assert _match([BASE], []) == _match([], [_profile(1, BASE)])
    assert not _match([BASE], []).is_reporter


@pytest.mark.models
def test_group_photo_identities(models_dir):
    # T-05 na zdjęciach: profil z 3 wariantów twarzy nr 0, pozostałe 5 to przechodnie.
    from velum_engine.vision.faces import FaceDetector
    from velum_engine.vision.settings import VisionSettings

    detector = FaceDetector(VisionSettings(models_dir=models_dir), embeddings=True)
    photo = group_photo()
    faces = sorted(detector.detect(photo), key=lambda f: f.x0)
    variants = [
        photo[:, ::-1].copy(),
        np.clip(photo.astype(np.float32) * 0.7, 0, 255).astype(np.uint8),
        cv2.resize(photo, None, fx=0.6, fy=0.6, interpolation=cv2.INTER_AREA),
    ]
    reporter_x = (faces[0].x0 + faces[0].x1) / 2
    gallery = []
    for i, img in enumerate(variants):
        found = detector.detect(img)
        width = img.shape[1]
        x = {0: width - reporter_x, 1: reporter_x, 2: reporter_x * 0.6}[i]
        nearest = min(found, key=lambda f: abs((f.x0 + f.x1) / 2 - x))
        gallery.append(nearest.payload)
    profile = _profile(7, *gallery)

    results = [_match([f.payload], [profile]) for f in faces]

    assert results[0].is_reporter
    assert not any(r.is_reporter or r.needs_review for r in results[1:])
