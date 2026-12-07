"""Numer próby bieżącego etapu zadania (analiza albo render).

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-07
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Istniejące zadania liczą próby etapu od nowa: limit ponowień obowiązuje od teraz.
    op.add_column(
        "jobs",
        sa.Column("stage_attempt", sa.Integer(), nullable=False, server_default=sa.text("0")),
    )
    op.alter_column("jobs", "stage_attempt", server_default=None)


def downgrade() -> None:
    op.drop_column("jobs", "stage_attempt")
