"""Zadania, sejf oryginałów i ustawienia retencji.

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-05
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from app.models.settings import DEFAULT_MAX_RETENTION_S, DEFAULT_RETENTION_S

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

JOB_TYPE = postgresql.ENUM("plik", "transmisja", name="job_type", create_type=False)
JOB_STATUS = postgresql.ENUM(
    "w_kolejce",
    "analiza",
    "do_przegladu",
    "zatwierdzone",
    "odrzucone",
    "eksport",
    "gotowe",
    "blad",
    "wygasle",
    name="job_status",
    create_type=False,
)


def upgrade() -> None:
    bind = op.get_bind()
    JOB_TYPE.create(bind)
    JOB_STATUS.create(bind)
    op.create_table(
        "jobs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("owner_id", sa.Integer(), nullable=False),
        sa.Column("type", JOB_TYPE, nullable=False),
        sa.Column("status", JOB_STATUS, nullable=False),
        sa.Column("retention_s", sa.Integer(), nullable=False),
        sa.Column("key_id", sa.String(32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("analyzed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id", name="pk_jobs"),
        sa.ForeignKeyConstraint(
            ["owner_id"], ["users.id"], name="fk_jobs_owner_id_users", ondelete="RESTRICT"
        ),
        sa.CheckConstraint(
            "retention_s BETWEEN 5 AND 604800", name=op.f("ck_jobs_retention_range")
        ),
    )
    op.create_index("ix_jobs_owner_id", "jobs", ["owner_id"])
    op.create_index("ix_jobs_status", "jobs", ["status"])
    op.create_index("ix_jobs_expires_at", "jobs", ["expires_at"])
    op.create_table(
        "vault_entries",
        sa.Column("job_id", sa.Uuid(), nullable=False),
        sa.Column("encrypted_blob_path", sa.String(255), nullable=True),
        sa.Column("iv", sa.LargeBinary(), nullable=True),
        sa.Column("auth_tag", sa.LargeBinary(), nullable=True),
        sa.Column("wrapped_key", sa.LargeBinary(), nullable=False),
        sa.Column("algorithm", sa.String(16), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("job_id", name="pk_vault_entries"),
        sa.ForeignKeyConstraint(
            ["job_id"], ["jobs.id"], name="fk_vault_entries_job_id_jobs", ondelete="CASCADE"
        ),
        sa.CheckConstraint(
            "algorithm = 'AES-256-GCM'", name=op.f("ck_vault_entries_algorithm_fixed")
        ),
    )
    settings = op.create_table(
        "system_settings",
        sa.Column("id", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("default_retention_s", sa.Integer(), nullable=False),
        sa.Column("max_retention_s", sa.Integer(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_system_settings"),
        sa.CheckConstraint("id = 1", name=op.f("ck_system_settings_single_row")),
        sa.CheckConstraint(
            "5 <= default_retention_s AND default_retention_s <= max_retention_s"
            " AND max_retention_s <= 604800",
            name=op.f("ck_system_settings_retention_order"),
        ),
    )
    op.execute(
        settings.insert().values(
            id=1,
            default_retention_s=DEFAULT_RETENTION_S,
            max_retention_s=DEFAULT_MAX_RETENTION_S,
            updated_at=sa.func.now(),
        )
    )


def downgrade() -> None:
    op.drop_table("system_settings")
    op.drop_table("vault_entries")
    op.drop_index("ix_jobs_expires_at", table_name="jobs")
    op.drop_index("ix_jobs_status", table_name="jobs")
    op.drop_index("ix_jobs_owner_id", table_name="jobs")
    op.drop_table("jobs")
    bind = op.get_bind()
    JOB_STATUS.drop(bind)
    JOB_TYPE.drop(bind)
