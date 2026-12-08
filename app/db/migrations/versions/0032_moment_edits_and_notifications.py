"""Moments: non-destructive edits on media, and notification types for likes, comments, follows and reviews.

Revision ID: 0032_moment_edits_notifs
Revises: 0031_moments
Create Date: 2026-12-06

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0032_moment_edits_notifs"
down_revision: Union[str, None] = "0031_moments"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_NEW_TYPES = ("moment_like", "moment_comment", "new_follower", "moment_review")


def upgrade() -> None:
    op.add_column("moment_media", sa.Column("edits", sa.JSON(), nullable=True))
    with op.get_context().autocommit_block():
        for value in _NEW_TYPES:
            op.execute(f"ALTER TYPE notification_type_enum ADD VALUE IF NOT EXISTS '{value}'")


def downgrade() -> None:
    op.drop_column("moment_media", "edits")
    # PostgreSQL cannot drop individual enum values; the added notification types are left in place (harmless).
