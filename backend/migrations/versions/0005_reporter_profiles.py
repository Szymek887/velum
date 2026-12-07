"""Profile reporterów (WF-42): zaszyfrowane wektory cech twarzy i głosu.

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-07
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "reporter_profiles",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("photo_count", sa.Integer(), nullable=False),
        sa.Column("face_enc", sa.LargeBinary(), nullable=False),
        sa.Column("voice_enc", sa.LargeBinary(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by", sa.Integer(), nullable=True),
        sa.PrimaryKeyConstraint("id", name="pk_reporter_profiles"),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["users.id"],
            name="fk_reporter_profiles_created_by_users",
            ondelete="SET NULL",
        ),
        sa.CheckConstraint(
            "char_length(name) BETWEEN 1 AND 128", name=op.f("ck_reporter_profiles_name_length")
        ),
        sa.CheckConstraint("photo_count >= 3", name=op.f("ck_reporter_profiles_photo_count")),
    )


def downgrade() -> None:
    op.drop_table("reporter_profiles")
