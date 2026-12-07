"""Wysyłki, konfiguracja i parametry zadań, wyniki analizy i pliki wynikowe.

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-06
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Wartości wpisane na sztywno: migracja nie może zmieniać się razem z kodem.
ENUMS = {
    "container": ("mp4", "mov", "mp3"),
    "video_codec": ("h264", "h265", "brak"),
    "audio_codec": ("aac", "mp3"),
    "language": ("pl", "en", "auto"),
    "mask_style": ("wypelnienie", "pikselizacja"),
    "audio_redaction": ("bip", "cisza"),
    "track_category": ("twarz", "tablica", "tekst", "recznie"),
    "track_source": ("auto", "redaktor"),
}


def _enum(name: str) -> postgresql.ENUM:
    return postgresql.ENUM(*ENUMS[name], name=name, create_type=False)


def upgrade() -> None:
    bind = op.get_bind()
    for name in ENUMS:
        _enum(name).create(bind)

    # Kolumny NOT NULL dostają wartość dla istniejących wierszy, potem domyślna znika.
    with_defaults = {
        "source": (sa.String(255), sa.text("''")),
        "categories": (
            postgresql.ARRAY(sa.String(16)),
            sa.text("ARRAY['twarze','tekst','glos']::varchar[]"),
        ),
        "text_strict_mode": (sa.Boolean(), sa.text("false")),
        "language": (_enum("language"), sa.text("'auto'")),
        "reporter_ids": (postgresql.ARRAY(sa.Integer()), sa.text("'{}'::integer[]")),
        "mask_style": (_enum("mask_style"), sa.text("'wypelnienie'")),
        "audio_redaction": (_enum("audio_redaction"), sa.text("'bip'")),
        "progress": (sa.Float(), sa.text("0")),
        "attempt": (sa.Integer(), sa.text("0")),
    }
    for name, (type_, default) in with_defaults.items():
        op.add_column("jobs", sa.Column(name, type_, nullable=False, server_default=default))
        op.alter_column("jobs", name, server_default=None)
    op.add_column("jobs", sa.Column("batch_id", sa.Uuid(), nullable=True))
    op.add_column("jobs", sa.Column("container", _enum("container"), nullable=True))
    op.add_column("jobs", sa.Column("video_codec", _enum("video_codec"), nullable=True))
    op.add_column("jobs", sa.Column("audio_codec", _enum("audio_codec"), nullable=True))
    op.add_column("jobs", sa.Column("width", sa.Integer(), nullable=True))
    op.add_column("jobs", sa.Column("height", sa.Integer(), nullable=True))
    op.add_column("jobs", sa.Column("duration_s", sa.Integer(), nullable=True))
    op.add_column("jobs", sa.Column("media", postgresql.JSONB(), nullable=True))
    op.add_column("jobs", sa.Column("eta_s", sa.Integer(), nullable=True))
    op.add_column("jobs", sa.Column("error", sa.String(255), nullable=True))
    op.add_column("jobs", sa.Column("heartbeat_at", sa.DateTime(timezone=True), nullable=True))
    op.create_index("ix_jobs_batch_id", "jobs", ["batch_id"])
    op.create_check_constraint(
        op.f("ck_jobs_categories_not_empty"), "jobs", "cardinality(categories) >= 1"
    )
    op.create_check_constraint(
        op.f("ck_jobs_categories_known"),
        "jobs",
        "categories <@ ARRAY['twarze', 'tekst', 'glos']::varchar[]",
    )
    op.create_check_constraint(
        op.f("ck_jobs_progress_range"), "jobs", "progress >= 0 AND progress <= 1"
    )

    op.create_table(
        "uploads",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("owner_id", sa.Integer(), nullable=False),
        sa.Column("filename", sa.String(255), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("received_bytes", sa.BigInteger(), nullable=False),
        sa.Column("wrapped_key", sa.LargeBinary(), nullable=False),
        sa.Column("media", postgresql.JSONB(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_uploads"),
        sa.ForeignKeyConstraint(
            ["owner_id"], ["users.id"], name="fk_uploads_owner_id_users", ondelete="CASCADE"
        ),
        sa.CheckConstraint("size_bytes >= 1", name=op.f("ck_uploads_size_positive")),
        sa.CheckConstraint(
            "received_bytes >= 0 AND received_bytes <= size_bytes",
            name=op.f("ck_uploads_received_range"),
        ),
    )
    op.create_index("ix_uploads_owner_id", "uploads", ["owner_id"])
    op.create_index("ix_uploads_updated_at", "uploads", ["updated_at"])

    op.create_table(
        "tracks",
        sa.Column("id", sa.BigInteger(), sa.Identity(), nullable=False),
        sa.Column("job_id", sa.Uuid(), nullable=False),
        sa.Column("category", _enum("track_category"), nullable=False),
        sa.Column("frames_enc", sa.LargeBinary(), nullable=False),
        sa.Column("confidence", sa.Float(), nullable=False),
        sa.Column("is_reporter", sa.Boolean(), nullable=False),
        sa.Column("needs_review", sa.Boolean(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("source", _enum("track_source"), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_tracks"),
        sa.ForeignKeyConstraint(
            ["job_id"], ["jobs.id"], name="fk_tracks_job_id_jobs", ondelete="CASCADE"
        ),
    )
    op.create_index("ix_tracks_job_id", "tracks", ["job_id"])

    op.create_table(
        "speech_segments",
        sa.Column("id", sa.BigInteger(), sa.Identity(), nullable=False),
        sa.Column("job_id", sa.Uuid(), nullable=False),
        sa.Column("speaker", sa.String(64), nullable=False),
        sa.Column("is_reporter", sa.Boolean(), nullable=False),
        sa.Column("start_ms", sa.Integer(), nullable=False),
        sa.Column("end_ms", sa.Integer(), nullable=False),
        sa.Column("words_enc", sa.LargeBinary(), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_speech_segments"),
        sa.ForeignKeyConstraint(
            ["job_id"], ["jobs.id"], name="fk_speech_segments_job_id_jobs", ondelete="CASCADE"
        ),
        sa.CheckConstraint("start_ms <= end_ms", name=op.f("ck_speech_segments_time_order")),
    )
    op.create_index("ix_speech_segments_job_id", "speech_segments", ["job_id"])

    op.create_table(
        "result_files",
        sa.Column("job_id", sa.Uuid(), nullable=False),
        sa.Column("path", sa.String(512), nullable=False),
        sa.Column("filename", sa.String(255), nullable=False),
        sa.Column("container", _enum("container"), nullable=False),
        sa.Column("video_codec", _enum("video_codec"), nullable=False),
        sa.Column("audio_codec", _enum("audio_codec"), nullable=True),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("job_id", name="pk_result_files"),
        sa.ForeignKeyConstraint(
            ["job_id"], ["jobs.id"], name="fk_result_files_job_id_jobs", ondelete="CASCADE"
        ),
    )


def downgrade() -> None:
    op.drop_table("result_files")
    op.drop_index("ix_speech_segments_job_id", table_name="speech_segments")
    op.drop_table("speech_segments")
    op.drop_index("ix_tracks_job_id", table_name="tracks")
    op.drop_table("tracks")
    op.drop_index("ix_uploads_updated_at", table_name="uploads")
    op.drop_index("ix_uploads_owner_id", table_name="uploads")
    op.drop_table("uploads")
    for name in (
        "ck_jobs_progress_range",
        "ck_jobs_categories_known",
        "ck_jobs_categories_not_empty",
    ):
        op.drop_constraint(op.f(name), "jobs", type_="check")
    op.drop_index("ix_jobs_batch_id", table_name="jobs")
    for column in (
        "heartbeat_at",
        "error",
        "eta_s",
        "media",
        "duration_s",
        "height",
        "width",
        "audio_codec",
        "video_codec",
        "container",
        "batch_id",
        "attempt",
        "progress",
        "audio_redaction",
        "mask_style",
        "reporter_ids",
        "language",
        "text_strict_mode",
        "categories",
        "source",
    ):
        op.drop_column("jobs", column)
    bind = op.get_bind()
    for name in reversed(ENUMS):
        _enum(name).drop(bind)
