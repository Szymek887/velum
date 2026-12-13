import time

import numpy as np
import pytest

from velum_engine.vision.geometry import Detection
from velum_engine.vision.tracking import ObjectTracker, Word

FPS = 25
W, H = 1280, 720


def _tracker(**kw) -> ObjectTracker:
    return ObjectTracker(FPS, W, H, threshold=kw.pop("threshold", 0.5), **kw)


def _face(frame: int, *, x0: float = 100, score: float = 0.9, payload=None) -> Detection:
    x = x0 + 2 * frame
    return Detection(x, 100, x + 60, 180, score, payload)


def _frames(obj) -> list[int]:
    return [b.frame for b in obj.boxes]


def test_occlusion_half_second_keeps_mask():
    t = _tracker()
    for f in range(61):
        t.update(f, [_face(f)] if f <= 20 or f >= 33 else [])

    objects = t.finish(61)

    assert len(objects) == 1
    obj = objects[0]
    assert _frames(obj) == list(range(61))
    box27 = obj.boxes[27]
    assert obj.boxes[20].x < box27.x < obj.boxes[33].x


def test_gap_over_one_second_splits_track():
    t = _tracker()
    for f in range(100):
        t.update(f, [_face(0)] if f < 20 or f >= 60 else [])

    objects = t.finish(100)

    assert len(objects) == 2
    covered = sorted(f for o in objects for f in _frames(o))
    assert covered == list(range(20)) + list(range(60, 100))


def test_unconfirmed_detection_is_kept():
    t = _tracker()
    for f in range(10):
        t.update(f, [_face(0)] if f == 4 else [])

    objects = t.finish(10)

    assert [_frames(o) for o in objects] == [[4]]


def test_low_confidence_detection_is_kept():
    t = _tracker(threshold=0.5)
    for f in range(10):
        t.update(f, [_face(f, score=0.5)])

    objects = t.finish(10)

    assert sorted(f for o in objects for f in _frames(o)) == list(range(10))


def test_stride_pads_track_ends():
    t = _tracker(stride=5)
    for f in range(0, 30, 5):
        t.update(f, [_face(f)] if f in (10, 15, 20) else [])

    objects = t.finish(30)

    assert [_frames(o) for o in objects] == [list(range(6, 25))]


def test_track_ends_clipped_to_material():
    t = _tracker(stride=5)
    t.update(0, [_face(0)])
    t.update(5, [_face(5)])

    objects = t.finish(7)

    assert _frames(objects[0]) == list(range(7))


def test_two_objects_stay_separate():
    t = _tracker()
    for f in range(30):
        t.update(f, [_face(f, x0=100), Detection(900 - 2 * f, 400, 960 - 2 * f, 480, 0.9)])

    objects = t.finish(30)

    assert len(objects) == 2
    assert all(_frames(o) == list(range(30)) for o in objects)


def test_samples_keep_best_scores():
    t = _tracker(keep_samples=2)
    scores = [0.6, 0.95, 0.7, 0.9, 0.8]
    for f, s in enumerate(scores):
        t.update(f, [_face(f, score=s, payload=f"p{f}")])

    (obj,) = t.finish(5)

    assert sorted(obj.samples) == ["p1", "p3"]
    assert obj.scores == scores


def test_boxes_are_detector_boxes_not_smoothed():
    t = _tracker()
    dets = [Detection(100 + 7 * (f % 2), 100, 160, 180, 0.9) for f in range(6)]
    for f, d in enumerate(dets):
        t.update(f, [d])

    (obj,) = t.finish(6)

    assert [b.x for b in obj.boxes] == [100, 107, 100, 107, 100, 107]


def test_gap_just_under_one_second_keeps_mask():
    # WF-13: luka 24 klatek przy 25 kl/s (0,96 s) nie może rozerwać ścieżki.
    t = _tracker()
    for f in range(60):
        t.update(f, [_face(f)] if f <= 10 or f >= 35 else [])

    objects = t.finish(60)

    assert len(objects) == 1
    assert _frames(objects[0]) == list(range(60))


def test_gap_with_stride_keeps_mask():
    # Analiza co 5. klatkę: zasłonięcie na 0,6 s nadal daje ciągłą maskę.
    t = _tracker(stride=5)
    for f in range(0, 80, 5):
        t.update(f, [_face(f)] if f <= 20 or f >= 40 else [])

    objects = t.finish(80)

    assert len(objects) == 1
    assert _frames(objects[0]) == list(range(80))


def test_finish_scales_with_many_short_tracks():
    # Tłoczny, długi materiał: tysiące krótkich ścieżek nie mogą blokować końca analizy
    # (finish nie zapisuje znaku życia, a watchdog ponawia zadanie po 300 s).
    t = _tracker()
    frames = 8_000
    for f in range(frames):
        k = f // 10  # co 10 klatek w każdym z 4 pasów pojawia się nowa osoba
        t.update(
            f,
            [
                Detection(x, y, x + 60, y + 80, 0.9)
                for lane in range(4)
                for x, y in [(100 + lane * 280 + (k % 3) * 90, 100 + (k % 5) * 110)]
            ],
        )
    start = time.perf_counter()
    objects = t.finish(frames)
    elapsed = time.perf_counter() - start

    assert len(objects) >= 3_000
    assert elapsed < 2, elapsed


def _vec(i: int) -> np.ndarray:
    v = np.zeros(512, np.float32)
    v[i] = 1.0
    return v


REPORTER, STRANGER = _vec(0), _vec(1)


def _identity_tracker(**kw) -> ObjectTracker:
    return _tracker(keep_samples=10, same_identity=0.35, **kw)


def _owner(objects, frame: int, who: np.ndarray) -> list:
    """Ścieżki z ramką w klatce ``frame``, których próbki to wyłącznie ``who``."""
    return [
        o
        for o in objects
        if frame in _frames(o) and o.samples and all(np.array_equal(s, who) for s in o.samples)
    ]


def test_identity_change_after_gap_splits_track():
    # Osoba postronna pojawia się w miejscu zgubionego reportera w ciągu 1 s: ByteTrack daje
    # jej ten sam numer, ale jej ramki nie mogą trafić do ścieżki z próbkami reportera.
    t = _identity_tracker()
    for f in range(120):
        if f < 50:
            t.update(f, [Detection(500, 300, 600, 420, 0.95, REPORTER)])
        elif f >= 60:
            t.update(f, [Detection(530, 310, 630, 430, 0.80, STRANGER)])
        else:
            t.update(f, [])

    objects = t.finish(120)

    for o in objects:
        kinds = {int(np.argmax(s)) for s in o.samples}
        assert len(kinds) == 1, f"ścieżka łączy dwie osoby: {kinds}"
    reporter_frames = {f for o in objects if o.samples[0][0] == 1 for f in _frames(o)}
    assert max(reporter_frames) < 60
    # Luka między osobami jest zamaskowana ścieżką osoby postronnej.
    assert all(_owner(objects, f, STRANGER) for f in range(50, 120))


def test_identity_change_without_gap_splits_track():
    t = _identity_tracker()
    for f in range(60):
        who = REPORTER if f < 30 else STRANGER
        t.update(f, [Detection(500, 300, 600, 420, 0.9, who)])

    objects = t.finish(60)

    assert all(_owner(objects, f, REPORTER) for f in range(30))
    assert all(_owner(objects, f, STRANGER) for f in range(30, 60))
    assert not any(_owner(objects, f, REPORTER) for f in range(30, 60))


def test_single_frame_of_other_identity_not_hidden_in_reporter_track():
    # Klatka z inną osobą (także o niskiej pewności) w środku ścieżki reportera.
    t = _identity_tracker(threshold=0.6)
    for f in range(21):
        if f == 10:
            t.update(f, [Detection(502, 300, 602, 420, 0.5, STRANGER)])
        else:
            t.update(f, [Detection(500, 300, 600, 420, 0.95, REPORTER)])

    objects = t.finish(21)

    # Ramka osoby postronnej (x = 502) jest tylko w ścieżce z jej próbkami. Ścieżki reportera
    # mogą mieć w tej klatce most (interpolację między swoimi końcami), ale nie jej ramkę.
    holders = [o for o in objects if any(b.frame == 10 and b.x == 502 for b in o.boxes)]
    assert holders
    assert holders == _owner(objects, 10, STRANGER)


def test_same_identity_keeps_one_track():
    rng = np.random.default_rng(0)
    t = _identity_tracker()
    for f in range(40):
        noisy = REPORTER + 0.05 * rng.standard_normal(512).astype(np.float32)
        t.update(f, [_face(f, payload=noisy / np.linalg.norm(noisy))])

    (obj,) = t.finish(40)

    assert _frames(obj) == list(range(40))


@pytest.mark.parametrize(("speed", "gap"), [(5, 9), (10, 9), (10, 19), (20, 9)])
def test_object_stopping_during_short_miss_keeps_mask(speed, gap):
    # WF-13: obiekt zatrzymuje się, gdy detektor go gubi. Filtr Kalmana przewiduje dalszy
    # ruch, więc ByteTrack zakłada nową ścieżkę, a luka (< 1 s) nie może zostać odsłonięta.
    t = _tracker()
    for f in range(80):
        x = 100 + speed * min(f, 20)
        missed = 20 < f < 21 + gap
        t.update(f, [] if missed else [Detection(x, 300, x + 60, 370, 0.9)])

    objects = t.finish(80)

    covered = {f for o in objects for f in _frames(o)}
    assert covered == set(range(80))


def test_restarted_track_not_bridged_after_one_second():
    t = _tracker()
    for f in range(100):
        x = 100 + 5 * min(f, 20)
        missed = 20 < f < 60  # 39 klatek, ponad 1 s
        t.update(f, [] if missed else [Detection(x, 300, x + 60, 370, 0.9)])

    objects = t.finish(100)

    covered = {f for o in objects for f in _frames(o)}
    assert covered == set(range(21)) | set(range(60, 100))


def test_distant_objects_not_bridged():
    # Jeden obiekt znika, drugi pojawia się daleko: nie ma czego wypełniać.
    t = _tracker()
    for f in range(40):
        if f <= 10:
            t.update(f, [Detection(100, 100, 160, 180, 0.9)])
        elif f >= 15:
            t.update(f, [Detection(1000, 500, 1060, 580, 0.9)])
        else:
            t.update(f, [])

    objects = t.finish(40)

    covered = {f for o in objects for f in _frames(o)}
    assert covered == set(range(11)) | set(range(15, 40))


def test_tracker_keeps_bounded_number_of_vectors():
    # 30 min materiału to dziesiątki tysięcy wektorów twarzy na osobę; ścieżka trzyma tylko
    # najlepsze próbki i ostatnie wektory do porównania osób, a nie wszystkie.
    import gc
    import weakref

    t = _identity_tracker()
    refs = []
    for f in range(500):
        noisy = REPORTER + 0.01 * np.float32(f % 7)
        vector = noisy / np.linalg.norm(noisy)
        refs.append(weakref.ref(vector))
        t.update(f, [_face(0, score=0.5 + (f % 10) / 100, payload=vector)])
        del vector, noisy
    gc.collect()

    alive = sum(r() is not None for r in refs)
    assert alive <= 10 + 5 + 1  # keep_samples + ostatnie wektory + detekcja niepotwierdzona
    (obj,) = t.finish(500)
    assert len(obj.samples) == 10


def _word_at(frame: int, text: str, pii: bool = False) -> Detection:
    return Detection(100, 600, 160, 630, 0.9, Word(text, pii))


def test_name_flag_does_not_spread_to_later_words_in_same_place():
    # Napis dialogowy: w tym samym miejscu najpierw nazwisko, potem zwykłe słowa.
    t = _tracker(words=True)
    for f in range(30):
        if f < 10:
            t.update(f, [_word_at(f, "Kowalski", pii=True)])
        else:
            t.update(f, [_word_at(f, "came" if f < 20 else "the")])

    objects = t.finish(30)

    flagged = sorted(f for o in objects if o.flagged for f in _frames(o))
    assert flagged == list(range(10))


def test_ocr_misreads_of_one_word_stay_in_one_flagged_track():
    t = _tracker(words=True)
    readings = ["Kesklinn", "Keskiinn", "Kesklinn,", "Kesklinn:"]
    for f in range(20):
        t.update(f, [_word_at(f, readings[f % 4], pii=f == 3)])

    objects = t.finish(20)

    assert len(objects) == 1 and objects[0].flagged
    assert _frames(objects[0]) == list(range(20))
