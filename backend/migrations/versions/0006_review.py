"""Przegląd i korekty (M6): zakres klatek i śledzenie ścieżek, korekty i podglądy zadania.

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

TRACKING_STATE = postgresql.ENUM("w_toku", "gotowe", "blad", name="tracking_state")


def upgrade() -> None:
    TRACKING_STATE.create(op.get_bind())
    # Zakres ścieżek zapisanych przed M6 jest liczony przy pierwszym odczycie przeglądu
    # (ramki są zaszyfrowane kluczem zadania, którego migracja nie ma).
    op.add_column("tracks", sa.Column("first_frame", sa.Integer(), nullable=True))
    op.add_column("tracks", sa.Column("last_frame", sa.Integer(), nullable=True))
    op.add_column(
        "tracks",
        sa.Column(
            "tracking",
            postgresql.ENUM(name="tracking_state", create_type=False),
            nullable=True,
        ),
    )
    op.add_column("tracks", sa.Column("tracking_first", sa.Integer(), nullable=True))
    op.add_column("tracks", sa.Column("tracking_last", sa.Integer(), nullable=True))
    op.add_column(
        "tracks",
        sa.Column("tracking_hold", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )
    op.alter_column("tracks", "tracking_hold", server_default=None)
    op.add_column("tracks", sa.Column("tracking_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column(
        "tracks", sa.Column("tracking_seen_at", sa.DateTime(timezone=True), nullable=True)
    )
    for name in ("corrections", "preview_version"):
        op.add_column(
            "jobs", sa.Column(name, sa.Integer(), nullable=False, server_default=sa.text("0"))
        )
        op.alter_column("jobs", name, server_default=None)
    op.add_column(
        "jobs",
        sa.Column(
            "preview_original", sa.Boolean(), nullable=False, server_default=sa.text("false")
        ),
    )
    op.alter_column("jobs", "preview_original", server_default=None)
    op.add_column("jobs", sa.Column("preview_result_version", sa.Integer(), nullable=True))
    op.add_column("jobs", sa.Column("preview_error", sa.String(255), nullable=True))


def downgrade() -> None:
    for column in (
        "preview_error",
        "preview_result_version",
        "preview_original",
        "preview_version",
        "corrections",
    ):
        op.drop_column("jobs", column)
    for column in (
        "tracking_seen_at",
        "tracking_at",
        "tracking_hold",
        "tracking_last",
        "tracking_first",
        "tracking",
        "last_frame",
        "first_frame",
    ):
        op.drop_column("tracks", column)
    TRACKING_STATE.drop(op.get_bind())
