"""Moments can carry a sound (an uploaded file or an online track) over a photo, words or a video.

Revision ID: 0038_moment_sound
Revises: 0037_performance_indexes
Create Date: 2026-12-12
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0038_moment_sound"
down_revision: Union[str, None] = "0037_performance_indexes"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("moments", sa.Column("sound_public_id", sa.String(length=255), nullable=True))
    op.add_column("moments", sa.Column("sound_url", sa.String(length=600), nullable=True))
    op.add_column("moments", sa.Column("sound_title", sa.String(length=160), nullable=True))
    op.add_column("moments", sa.Column("sound_source", sa.String(length=12), nullable=True))
    op.add_column("moments", sa.Column("sound_start_s", sa.Float(), nullable=False, server_default="0"))
    op.add_column("moments", sa.Column("sound_volume", sa.Integer(), nullable=False, server_default="100"))


def downgrade() -> None:
    for col in ("sound_volume", "sound_start_s", "sound_source", "sound_title", "sound_url", "sound_public_id"):
        op.drop_column("moments", col)
