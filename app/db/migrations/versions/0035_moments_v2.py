"""Moments v2: text-only posts, place coordinates, favourites, and profile visitors.

Revision ID: 0035_moments_v2
Revises: 0034_web_push
Create Date: 2026-12-09

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0035_moments_v2"
down_revision: Union[str, None] = "0034_web_push"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("moments", sa.Column("place_lat", sa.Float(), nullable=True))
    op.add_column("moments", sa.Column("place_lng", sa.Float(), nullable=True))

    op.create_table(
        "moment_favorites",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("moment_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("moments.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("moment_id", "user_id", name="uq_moment_favorite"),
    )
    op.create_index("ix_moment_favorites_moment_id", "moment_favorites", ["moment_id"])
    op.create_index("ix_moment_favorites_user_id", "moment_favorites", ["user_id"])

    op.create_table(
        "profile_visits",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("profile_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("visitor_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("last_visit_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("profile_id", "visitor_id", name="uq_profile_visit"),
    )
    op.create_index("ix_profile_visits_profile_id", "profile_visits", ["profile_id"])


def downgrade() -> None:
    op.drop_index("ix_profile_visits_profile_id", table_name="profile_visits")
    op.drop_table("profile_visits")
    op.drop_index("ix_moment_favorites_user_id", table_name="moment_favorites")
    op.drop_index("ix_moment_favorites_moment_id", table_name="moment_favorites")
    op.drop_table("moment_favorites")
    op.drop_column("moments", "place_lng")
    op.drop_column("moments", "place_lat")
