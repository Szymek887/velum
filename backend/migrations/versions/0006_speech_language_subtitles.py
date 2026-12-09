"""Język segmentu mowy i napisy pliku wynikowego (M5).

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-09
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Typ ``language`` istnieje od migracji 0003 (język zadania); tu tylko go używamy.
LANGUAGE = postgresql.ENUM("pl", "en", "auto", name="language", create_type=False)


def upgrade() -> None:
    op.add_column("speech_segments", sa.Column("language", LANGUAGE, nullable=True))
    op.add_column("result_files", sa.Column("subtitles_path", sa.String(512), nullable=True))


def downgrade() -> None:
    op.drop_column("result_files", "subtitles_path")
    op.drop_column("speech_segments", "language")
