import io
import time
from datetime import timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app import processing
from app.crypto.keys import KeyProvider
from app.models import AuditLog, Job, JobStatus, Role, Track
from app.vault.service import Vault
from tests.factories import make_job, make_user
from velum_engine.analyzers import NullAudioAnalyzer, NullVideoAnalyzer
from velum_engine.contract import Box, TrackCategory
from velum_engine.contract import Track as TrackResult
from velum_engine.media import probe
from velum_engine.testing import make_media

KEYS = KeyProvider(bytes(range(32)))


@pytest.fixture
def vault(db, tmp_path) -> Vault:
    return Vault(db, KEYS, tmp_path)


@pytest.fixture
def owner(db):
    return make_user(db, login="operator", role=Role.OPERATOR)


def _job(
    db, vault, owner, *, frames: int = 10, attempt: int = 1, stage_attempt: int = 1, **overrides
) -> Job:
    buf = io.BytesIO()
    make_media(buf, frames=frames)
    buf.seek(0)
    info = probe(buf)
    job = make_job(
        db,
        owner=owner,
        attempt=attempt,
        stage_attempt=stage_attempt,
        media=info.to_json(),
        **overrides,
    )
    vault.create(job)
    vault.write_original(job.id, buf)
    db.commit()
    return job


def _audit(db, action: str) -> list[AuditLog]:
    return list(db.scalars(select(AuditLog).where(AuditLog.action == action)))


def _analyzers(video=None):
    return lambda: (video or NullVideoAnalyzer(), NullAudioAnalyzer())


def test_analysis_moves_job_to_review(db, vault, owner, frozen_clock):
    job = _job(db, vault, owner)

    processing.run_analysis(db, vault, job.id, 1, analyzers=_analyzers())

    db.expire_all()
    job = db.get(Job, job.id)
    assert job.status == JobStatus.DO_PRZEGLADU
    assert job.analyzed_at == frozen_clock.now
    assert (job.progress, job.eta_s) == (1.0, None)
    assert len(_audit(db, "job.analyzed")) == 1


def test_detected_tracks_are_saved(db, vault, owner):
    job = _job(db, vault, owner)

    class OneFace(NullVideoAnalyzer):
        def finish(self):
            return [TrackResult(TrackCategory.TWARZ, [Box(0, 1, 2, 30, 40)], 0.8)]

    processing.run_analysis(db, vault, job.id, 1, analyzers=_analyzers(OneFace()))

    assert db.scalar(select(func.count()).select_from(Track)) == 1


def test_progress_and_eta_are_reported(db, vault, owner, frozen_clock, _engine):
    job = _job(db, vault, owner, frames=10)
    seen: list[tuple[float, int | None]] = []

    class Slow(NullVideoAnalyzer):
        def process(self, index, rgb):
            super().process(index, rgb)
            if index == 5:
                with Session(_engine) as other:
                    row = other.get(Job, job.id)
                    seen.append((row.progress, row.eta_s, row.status))
            frozen_clock.advance(timedelta(seconds=3))

    processing.run_analysis(db, vault, job.id, 1, analyzers=_analyzers(Slow()))

    progress, eta, status = seen[0]
    assert status == JobStatus.ANALIZA
    assert 0 < progress < 1
    assert eta > 0


def test_stale_attempt_does_nothing(db, vault, owner):
    job = _job(db, vault, owner, attempt=2)

    processing.run_analysis(db, vault, job.id, 1, analyzers=_analyzers())

    db.expire_all()
    assert db.get(Job, job.id).status == JobStatus.W_KOLEJCE


def test_superseded_during_analysis_stops_without_saving(db, vault, owner, frozen_clock, _engine):
    job = _job(db, vault, owner, frames=10)

    class Takeover(NullVideoAnalyzer):
        def process(self, index, rgb):
            if index == 3:
                with Session(_engine) as other:
                    other.execute(update(Job).where(Job.id == job.id).values(attempt=2))
                    other.commit()
            frozen_clock.advance(timedelta(seconds=3))

        def finish(self):
            return [TrackResult(TrackCategory.TWARZ, [Box(0, 1, 2, 30, 40)], 0.8)]

    processing.run_analysis(db, vault, job.id, 1, analyzers=_analyzers(Takeover()))

    db.expire_all()
    assert db.get(Job, job.id).status == JobStatus.ANALIZA
    assert db.scalar(select(func.count()).select_from(Track)) == 0
    assert _audit(db, "job.analyzed") == []


def test_superseded_after_last_progress_write_stops_without_saving(db, vault, owner, _engine):
    # Nowa próba powstaje po ostatnim zapisie postępu (zegar stoi, więc żadnego zapisu nie ma);
    # wykrywa ją dopiero sprawdzenie numeru próby pod blokadą wiersza przed zapisem wyników.
    job = _job(db, vault, owner, frames=10)

    class LateTakeover(NullVideoAnalyzer):
        def finish(self):
            with Session(_engine) as other:
                other.execute(update(Job).where(Job.id == job.id).values(attempt=2))
                other.commit()
            return [TrackResult(TrackCategory.TWARZ, [Box(0, 1, 2, 30, 40)], 0.8)]

    processing.run_analysis(db, vault, job.id, 1, analyzers=_analyzers(LateTakeover()))

    db.expire_all()
    assert db.get(Job, job.id).status == JobStatus.ANALIZA
    assert db.scalar(select(func.count()).select_from(Track)) == 0
    assert _audit(db, "job.analyzed") == []


def _heartbeat(engine, job_id):
    with Session(engine) as other:
        return other.get(Job, job_id).heartbeat_at


def test_keepalive_refreshes_heartbeat_while_analysis_reports_nothing(
    db, vault, owner, _engine, monkeypatch
):
    # Np. ładowanie modelu albo długi fragment Whispera: postęp stoi, heartbeat nie.
    monkeypatch.setattr(processing, "KEEPALIVE_INTERVAL", timedelta(milliseconds=50))
    job = _job(db, vault, owner, frames=3)
    seen = []

    class Quiet(NullVideoAnalyzer):
        def begin(self, info, config):
            super().begin(info, config)
            seen.append(_heartbeat(_engine, job.id))
            time.sleep(0.5)
            seen.append(_heartbeat(_engine, job.id))

    processing.run_analysis(db, vault, job.id, 1, analyzers=_analyzers(Quiet()))

    assert seen[1] > seen[0]
    db.expire_all()
    assert db.get(Job, job.id).status == JobStatus.DO_PRZEGLADU


def test_keepalive_stops_when_progress_is_silent_longer_than_stale_limit(
    db, vault, owner, _engine, monkeypatch
):
    # Zawieszona próba nie może być podtrzymywana bez końca: watchdog musi ją ponowić.
    monkeypatch.setattr(processing, "KEEPALIVE_INTERVAL", timedelta(milliseconds=50))
    monkeypatch.setattr(processing, "get_settings", lambda: SimpleNamespace(job_stale_s=0))
    job = _job(db, vault, owner, frames=3)
    seen = []

    class Hung(NullVideoAnalyzer):
        def begin(self, info, config):
            super().begin(info, config)
            seen.append(_heartbeat(_engine, job.id))
            time.sleep(0.3)
            seen.append(_heartbeat(_engine, job.id))

    processing.run_analysis(db, vault, job.id, 1, analyzers=_analyzers(Hung()))

    assert seen[1] == seen[0]


def test_keepalive_does_not_touch_superseded_attempt(db, vault, owner, _engine, monkeypatch):
    monkeypatch.setattr(processing, "KEEPALIVE_INTERVAL", timedelta(milliseconds=50))
    job = _job(db, vault, owner, frames=3)
    seen = []

    class Takeover(NullVideoAnalyzer):
        def begin(self, info, config):
            super().begin(info, config)
            with Session(_engine) as other:
                other.execute(
                    update(Job).where(Job.id == job.id).values(attempt=2, heartbeat_at=None)
                )
                other.commit()
            time.sleep(0.3)
            seen.append(_heartbeat(_engine, job.id))

    processing.run_analysis(db, vault, job.id, 1, analyzers=_analyzers(Takeover()))

    assert seen == [None]


def test_failure_marks_job_as_error(db, vault, owner, tmp_path):
    job = _job(db, vault, owner)
    path = tmp_path / "vault" / str(job.id) / "original.enc"
    path.write_bytes(path.read_bytes()[:200])

    processing.run_analysis(db, vault, job.id, 1, analyzers=_analyzers())

    db.expire_all()
    job = db.get(Job, job.id)
    assert job.status == JobStatus.BLAD
    assert job.error == "Błąd przetwarzania materiału"
    assert _audit(db, "job.failed")[0].details == {"stage": "analysis"}
    # Retencja biegnie od chwili błędu, więc oryginał nie zostaje na zawsze.
    assert job.expires_at is not None


def test_watchdog_requeues_stale_analysis(db, vault, owner, frozen_clock):
    stale = _job(db, vault, owner, status=JobStatus.ANALIZA)
    stale.heartbeat_at = frozen_clock.now - timedelta(minutes=6)
    fresh = _job(db, vault, owner, status=JobStatus.ANALIZA)
    fresh.heartbeat_at = frozen_clock.now - timedelta(minutes=1)
    db.commit()

    requeued = processing.watchdog(db, frozen_clock.now)

    assert requeued == [(stale.id, 2, "analysis")]
    db.expire_all()
    stale = db.get(Job, stale.id)
    # heartbeat_at oznacza teraz chwilę ponownego zlecenia (I3).
    assert (stale.status, stale.attempt, stale.stage_attempt) == (JobStatus.W_KOLEJCE, 2, 2)
    assert stale.heartbeat_at == frozen_clock.now
    assert db.get(Job, fresh.id).attempt == 1


def test_watchdog_gives_up_after_max_attempts(db, vault, owner, frozen_clock):
    job = _job(db, vault, owner, status=JobStatus.ANALIZA, attempt=3, stage_attempt=3)
    job.heartbeat_at = frozen_clock.now - timedelta(minutes=6)
    db.commit()

    assert processing.watchdog(db, frozen_clock.now) == []

    db.expire_all()
    failed = db.get(Job, job.id)
    assert failed.status == JobStatus.BLAD
    assert failed.expires_at == frozen_clock.now + timedelta(seconds=failed.retention_s)
    assert _audit(db, "job.failed")[0].details == {"stage": "analysis", "reason": "attempts"}


def test_render_has_own_attempt_limit(db, vault, owner, frozen_clock):
    # Analiza potrzebowała dwóch prób, zatwierdzenie podniosło numer zlecenia do 3; pierwsza
    # awaria renderu nadal musi skończyć się ponowieniem, a nie błędem.
    job = _job(db, vault, owner, status=JobStatus.EKSPORT, attempt=3, stage_attempt=1)
    job.heartbeat_at = frozen_clock.now - timedelta(minutes=6)
    db.commit()

    assert processing.watchdog(db, frozen_clock.now) == [(job.id, 4, "render")]

    db.expire_all()
    job = db.get(Job, job.id)
    assert (job.status, job.attempt, job.stage_attempt) == (JobStatus.ZATWIERDZONE, 4, 2)


def test_watchdog_ignores_queued_jobs(db, vault, owner, frozen_clock):
    # Pół godziny w kolejce za długimi analizami to normalna sytuacja.
    job = _job(db, vault, owner, created_at=frozen_clock.now - timedelta(minutes=30))

    assert processing.watchdog(db, frozen_clock.now) == []
    db.expire_all()
    assert db.get(Job, job.id).attempt == 1


def test_requeued_analysis_replaces_partial_results(db, vault, owner):
    job = _job(db, vault, owner)

    class OneFace(NullVideoAnalyzer):
        def finish(self):
            return [TrackResult(TrackCategory.TWARZ, [Box(0, 1, 2, 30, 40)], 0.8)]

    processing.run_analysis(db, vault, job.id, 1, analyzers=_analyzers(OneFace()))
    db.execute(update(Job).where(Job.id == job.id).values(status=JobStatus.W_KOLEJCE, attempt=2))
    db.commit()
    processing.run_analysis(db, vault, job.id, 2, analyzers=_analyzers(OneFace()))

    assert db.scalar(select(func.count()).select_from(Track)) == 1


def test_redelivered_message_of_running_attempt_is_ignored(db, vault, owner, frozen_clock):
    # Celery ponawia wiadomość po zabiciu procesu albo po visibility_timeout. Ta sama próba
    # nie może ruszyć drugi raz ani odświeżyć heartbeatu: inaczej plik zabijający workera
    # krążyłby bez końca, a watchdog nigdy by nie policzył prób.
    job = _job(db, vault, owner, status=JobStatus.ANALIZA)
    job.heartbeat_at = frozen_clock.now - timedelta(minutes=4)
    db.commit()

    processing.run_analysis(db, vault, job.id, 1, analyzers=_analyzers())

    db.expire_all()
    job = db.get(Job, job.id)
    assert job.status == JobStatus.ANALIZA
    assert job.heartbeat_at == frozen_clock.now - timedelta(minutes=4)
    assert _audit(db, "job.analyzed") == []


def test_late_failure_of_duplicate_does_not_break_finished_job(db, vault, owner):
    job = _job(db, vault, owner, status=JobStatus.DO_PRZEGLADU)

    processing.fail(db, job.id, 1, "analysis")

    db.expire_all()
    assert db.get(Job, job.id).status == JobStatus.DO_PRZEGLADU
    assert _audit(db, "job.failed") == []


def test_watchdog_reenqueues_job_lost_before_reaching_queue(db, vault, owner, frozen_clock):
    # Wysłanie do Redis nie powiodło się po commicie: zadanie czekałoby bez końca.
    job = _job(db, vault, owner, created_at=frozen_clock.now - timedelta(hours=2))

    assert processing.watchdog(db, frozen_clock.now) == [(job.id, 1, "analysis")]
    # Następne ponowienie dopiero po kolejnej godzinie, a nie co minutę.
    frozen_clock.advance(timedelta(minutes=30))
    assert processing.watchdog(db, frozen_clock.now) == []
    frozen_clock.advance(timedelta(minutes=31))
    assert processing.watchdog(db, frozen_clock.now) == [(job.id, 1, "analysis")]
    db.expire_all()
    assert db.get(Job, job.id).status == JobStatus.W_KOLEJCE


def test_watchdog_reenqueues_lost_render(db, vault, owner, frozen_clock):
    job = _job(db, vault, owner, status=JobStatus.ZATWIERDZONE, attempt=2)
    job.approved_at = frozen_clock.now - timedelta(hours=2)
    db.commit()

    assert processing.watchdog(db, frozen_clock.now) == [(job.id, 2, "render")]


class ConfigRecorder(NullVideoAnalyzer):
    def __init__(self) -> None:
        super().__init__()
        self.configs = []

    def begin(self, info, config) -> None:
        super().begin(info, config)
        self.configs.append(config)


def _reporter(db, owner) -> int:
    import numpy as np

    from app import reporters

    vectors = np.eye(3, 512, dtype=np.float32)
    profile = reporters.create(db, KEYS, name="Anna", embeddings=vectors, created_by=owner)
    db.commit()
    return profile.id


def test_analysis_receives_reporter_profiles(db, vault, owner):
    import numpy as np

    reporter = _reporter(db, owner)
    job = _job(db, vault, owner, reporter_ids=[reporter])
    recorder = ConfigRecorder()

    processing.run_analysis(db, vault, job.id, 1, analyzers=_analyzers(recorder))

    (config,) = recorder.configs
    (profile,) = config.reporters
    assert profile.id == reporter
    assert np.array_equal(profile.face, np.eye(3, 512, dtype=np.float32))


def test_deleted_reporter_ignored_in_analysis(db, vault, owner):
    from app import reporters

    reporter = _reporter(db, owner)
    job = _job(db, vault, owner, reporter_ids=[reporter])
    reporters.delete(db, reporter)
    db.commit()
    recorder = ConfigRecorder()

    processing.run_analysis(db, vault, job.id, 1, analyzers=_analyzers(recorder))

    db.expire_all()
    assert db.get(Job, job.id).status == JobStatus.DO_PRZEGLADU
    assert recorder.configs[0].reporters == ()


def test_default_analyzers_use_vision_and_speech_models():
    from velum_engine.audio.analyzer import SpeechAnalyzer
    from velum_engine.vision.analyzer import VisionAnalyzer

    video, audio = processing.default_analyzers()
    again_video, again_audio = processing.default_analyzers()

    assert isinstance(video, VisionAnalyzer)
    assert isinstance(audio, SpeechAnalyzer)
    # Modele ładowane raz na proces workera.
    assert again_video is video and again_audio is audio
    assert audio.settings == processing.get_settings().audio_settings()
