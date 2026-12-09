import time

import pytest

from velum_engine.vision.geometry import Detection
from velum_engine.vision.tracking import ObjectTracker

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
