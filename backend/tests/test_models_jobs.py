import uuid
from pathlib import Path

import pytest
import sqlalchemy
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError

from app.models import Job, ResultFile, Role, SpeechSegment, Track, Upload
from tests.factories import make_job, make_user
from velum_engine.contract import (
    AudioCodec,
    AudioRedaction,
    Category,
    Container,
    JobConfig,
    Language,
    MaskStyle,
    TrackCategory,
    TrackSource,
    VideoCodec,
)


@pytest.fixture
def owner(db):
    return make_user(db, login="operator", role=Role.OPERATOR)


def test_job_has_media_and_config_fields(db, owner):
    job = make_job(db, owner=owner)

    assert job.source == "nagranie.mp4"
    assert job.container == Container.MP4
    assert job.video_codec == VideoCodec.H264
    assert job.audio_codec == AudioCodec.AAC
    assert (job.width, job.height, job.duration_s) == (1280, 720, 10)
    assert set(job.categories) == set(Category)
    assert job.progress == 0
    assert job.attempt == 0
    assert job.reporter_ids == []


def test_job_requires_at_least_one_category(db, owner):
    with pytest.raises(IntegrityError):
        make_job(db, owner=owner, categories=[])


def test_job_progress_between_zero_and_one(db, owner):
    with pytest.raises(IntegrityError):
        make_job(db, owner=owner, progress=1.5)


def test_job_config_roundtrip(db, owner):
    job = make_job(
        db,
        owner=owner,
        categories=[Category.GLOS],
        text_strict_mode=True,
        language=Language.PL,
        mask_style=MaskStyle.PIKSELIZACJA,
        audio_redaction=AudioRedaction.CISZA,
    )
    db.expire_all()
    job = db.get(Job, job.id)

    assert job.config() == JobConfig(
        categories=frozenset({Category.GLOS}),
        text_strict_mode=True,
        language=Language.PL,
        reporter_ids=(),
        mask_style=MaskStyle.PIKSELIZACJA,
        audio_redaction=AudioRedaction.CISZA,
    )


def test_tracks_and_segments_deleted_with_job_cascade(db, owner):
    job = make_job(db, owner=owner)
    db.add(Track(job_id=job.id, category=TrackCategory.TWARZ, frames_enc=b"x", confidence=0.9))
    db.add(
        SpeechSegment(job_id=job.id, speaker="SPEAKER_00", start_ms=0, end_ms=10, words_enc=b"x")
    )
    db.commit()
    db.execute(sqlalchemy.delete(Job).where(Job.id == job.id))
    db.commit()

    assert db.scalar(select(func.count()).select_from(Track)) == 0
    assert db.scalar(select(func.count()).select_from(SpeechSegment)) == 0


def test_track_defaults(db, owner):
    job = make_job(db, owner=owner)
    track = Track(job_id=job.id, category=TrackCategory.TABLICA, frames_enc=b"x", confidence=0.5)
    db.add(track)
    db.commit()

    assert (track.enabled, track.is_reporter, track.needs_review) == (True, False, False)
    assert track.source == TrackSource.AUTO


def test_segment_start_not_after_end(db, owner):
    job = make_job(db, owner=owner)
    db.add(SpeechSegment(job_id=job.id, speaker="S", start_ms=10, end_ms=5, words_enc=b"x"))
    with pytest.raises(IntegrityError):
        db.commit()


def test_upload_received_cannot_exceed_size(db, owner):
    db.add(
        Upload(
            id=uuid.uuid4(),
            owner_id=owner.id,
            filename="a.mp4",
            size_bytes=10,
            received_bytes=11,
            wrapped_key=b"k",
        )
    )
    with pytest.raises(IntegrityError):
        db.commit()


def test_result_file_for_job(db, owner):
    job = make_job(db, owner=owner)
    db.add(
        ResultFile(
            job_id=job.id,
            path=f"results/{job.id}/nagranie_anon_20261206.mp4",
            filename="nagranie_anon_20261206.mp4",
            container=Container.MP4,
            video_codec=VideoCodec.H264,
            audio_codec=AudioCodec.AAC,
            size_bytes=5_000_000_000,
        )
    )
    db.commit()

    assert db.get(ResultFile, job.id).size_bytes == 5_000_000_000


def test_migration_0003_downgrade_and_upgrade(postgres_url):
    from alembic import command
    from alembic.config import Config

    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", postgres_url)
    config.attributes["configure_logger"] = False
    command.downgrade(config, "0002")
    command.upgrade(config, "head")


def test_migration_0006_downgrade_and_upgrade(postgres_url):
    from alembic import command
    from alembic.config import Config

    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", postgres_url)
    config.attributes["configure_logger"] = False
    command.downgrade(config, "0005")
    command.upgrade(config, "head")


def test_migrated_check_constraints_have_model_names(db):
    # Nazwy muszą zgadzać się z modelami, inaczej przyszła migracja nie znajdzie ograniczenia.
    names = set(db.scalars(text("SELECT conname FROM pg_constraint WHERE contype = 'c'")).all())
    assert {
        "ck_jobs_categories_not_empty",
        "ck_jobs_categories_known",
        "ck_jobs_progress_range",
        "ck_uploads_size_positive",
        "ck_uploads_received_range",
        "ck_speech_segments_time_order",
        "ck_reporter_profiles_name_length",
        "ck_reporter_profiles_photo_count",
    } <= names
    m3_tables = ("ck_jobs_", "ck_uploads_", "ck_tracks_", "ck_speech_segments_", "ck_reporter_")
    assert not [n for n in names if n.startswith(m3_tables) and "_ck_" in n]
