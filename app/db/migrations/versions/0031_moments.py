"""Moments: posts, media, likes, comments, follows, blocks, views, interests, reports; MOMENTS feature flag.

Revision ID: 0031_moments
Revises: 0030_share_links_and_reports
Create Date: 2026-12-05

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0031_moments"
down_revision: Union[str, None] = "0030_share_links_and_reports"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

UUID = postgresql.UUID(as_uuid=True)


def _id():
    return sa.Column("id", UUID, primary_key=True)


def _ts():
    return [
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    ]


def _created():
    return sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False)


def _fk(col, target, nullable=False, ondelete="CASCADE", index=False):
    return sa.Column(col, UUID, sa.ForeignKey(target, ondelete=ondelete), nullable=nullable, index=index)


def upgrade() -> None:
    # A new value on the shared flag enum. It cannot be used in the same transaction that adds it, hence the autocommit block.
    with op.get_context().autocommit_block():
        op.execute("ALTER TYPE feature_flag_enum ADD VALUE IF NOT EXISTS 'MOMENTS'")

    op.create_table(
        "moments", _id(), *_ts(),
        _fk("author_id", "users.id", index=True),
        sa.Column("caption", sa.String(2200)),
        sa.Column("hashtags", postgresql.ARRAY(sa.String(40)), nullable=False, server_default="{}"),
        sa.Column("place_name", sa.String(160)), sa.Column("destination", sa.String(160)), sa.Column("country_code", sa.String(2)),
        _fk("trip_id", "trips.id", nullable=True, ondelete="SET NULL"),
        sa.Column("language", sa.String(10)),
        sa.Column("visibility", sa.String(10), nullable=False, server_default="public"),
        sa.Column("allow_comments", sa.Boolean(), nullable=False, server_default="true"),
        sa.Column("status", sa.String(10), nullable=False, server_default="pending"),
        sa.Column("sensitivity", sa.String(10), nullable=False, server_default="none"),
        sa.Column("sensitive_labels", postgresql.ARRAY(sa.String(30)), nullable=False, server_default="{}"),
        sa.Column("moderation", sa.JSON()),
        sa.Column("moderated_at", sa.DateTime(timezone=True)), sa.Column("published_at", sa.DateTime(timezone=True)),
        sa.Column("duration_s", sa.Float()),
        sa.Column("like_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("comment_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("view_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("share_count", sa.Integer(), nullable=False, server_default="0"),
    )
    op.create_index("ix_moments_feed", "moments", ["status", "visibility", "published_at"])
    op.create_index("ix_moments_author_published", "moments", ["author_id", "published_at"])
    op.create_index("ix_moments_tags", "moments", ["hashtags"], postgresql_using="gin")

    op.create_table(
        "moment_media", _id(), *_ts(),
        _fk("moment_id", "moments.id", index=True),
        sa.Column("position", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("kind", sa.String(8), nullable=False),
        sa.Column("public_id", sa.String(255), nullable=False),
        sa.Column("version", sa.Integer()), sa.Column("width", sa.Integer()), sa.Column("height", sa.Integer()),
        sa.Column("duration_s", sa.Float()), sa.Column("bytes_size", sa.Integer()),
        sa.UniqueConstraint("moment_id", "position", name="uq_moment_media_position"),
    )

    op.create_table("moment_likes", _id(), _fk("moment_id", "moments.id", index=True), _fk("user_id", "users.id", index=True), _created(),
                    sa.UniqueConstraint("moment_id", "user_id", name="uq_moment_like"))

    op.create_table(
        "moment_comments", _id(), *_ts(),
        _fk("moment_id", "moments.id"), _fk("user_id", "users.id", index=True),
        _fk("parent_id", "moment_comments.id", nullable=True),
        sa.Column("kind", sa.String(6), nullable=False, server_default="text"),
        sa.Column("body", sa.String(1000)),
        sa.Column("audio_public_id", sa.String(255)), sa.Column("audio_duration_s", sa.Float()),
        sa.Column("gif_id", sa.String(64)), sa.Column("gif_url", sa.String(500)),
        sa.Column("status", sa.String(8), nullable=False, server_default="visible"),
        sa.Column("like_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("reply_count", sa.Integer(), nullable=False, server_default="0"),
    )
    op.create_index("ix_moment_comments_thread", "moment_comments", ["moment_id", "parent_id", "created_at"])

    op.create_table("moment_comment_likes", _id(), _fk("comment_id", "moment_comments.id", index=True),
                    _fk("user_id", "users.id"), _created(), sa.UniqueConstraint("comment_id", "user_id", name="uq_moment_comment_like"))

    op.create_table("user_follows", _id(), _fk("follower_id", "users.id", index=True), _fk("followee_id", "users.id", index=True), _created(),
                    sa.UniqueConstraint("follower_id", "followee_id", name="uq_user_follow"))
    op.create_table("user_blocks", _id(), _fk("blocker_id", "users.id", index=True), _fk("blocked_id", "users.id", index=True), _created(),
                    sa.UniqueConstraint("blocker_id", "blocked_id", name="uq_user_block"))

    op.create_table("moment_views", _id(), _fk("moment_id", "moments.id", index=True), _fk("viewer_id", "users.id"),
                    sa.Column("watched_ms", sa.Integer(), nullable=False, server_default="0"),
                    sa.Column("completed", sa.Boolean(), nullable=False, server_default="false"), _created())
    op.create_index("ix_moment_views_viewer_time", "moment_views", ["viewer_id", "created_at"])

    op.create_table("moment_interests", _id(), _fk("user_id", "users.id", index=True),
                    sa.Column("kind", sa.String(12), nullable=False), sa.Column("key", sa.String(80), nullable=False),
                    sa.Column("weight", sa.Float(), nullable=False, server_default="0"),
                    sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
                    sa.UniqueConstraint("user_id", "kind", "key", name="uq_moment_interest"))

    op.create_table(
        "moment_reports", _id(), *_ts(),
        _fk("moment_id", "moments.id", nullable=True, index=True), _fk("comment_id", "moment_comments.id", nullable=True),
        _fk("reporter_id", "users.id"),
        sa.Column("reason", sa.String(20), nullable=False), sa.Column("details", sa.String(500)),
        sa.Column("status", sa.String(12), nullable=False, server_default="open"),
        _fk("resolved_by", "users.id", nullable=True, ondelete="SET NULL"),
        sa.Column("resolved_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_moment_reports_status", "moment_reports", ["status"])

    # A paid plan's feature list REPLACES the free floor, so every existing plan must list MOMENTS or its subscribers would lose it.
    plans = sa.table("plans", sa.column("id", UUID), sa.column("included_feature_flags", sa.JSON()))
    bind = op.get_bind()
    for plan_id, flags in bind.execute(sa.select(plans.c.id, plans.c.included_feature_flags)).all():
        flags = list(flags or [])
        if "MOMENTS" not in flags:
            bind.execute(plans.update().where(plans.c.id == plan_id).values(included_feature_flags=flags + ["MOMENTS"]))


def downgrade() -> None:
    plans = sa.table("plans", sa.column("id", UUID), sa.column("included_feature_flags", sa.JSON()))
    bind = op.get_bind()
    for plan_id, flags in bind.execute(sa.select(plans.c.id, plans.c.included_feature_flags)).all():
        if "MOMENTS" in (flags or []):
            bind.execute(plans.update().where(plans.c.id == plan_id).values(included_feature_flags=[f for f in flags if f != "MOMENTS"]))
    for table in ("moment_reports", "moment_interests", "moment_views", "user_blocks", "user_follows",
                  "moment_comment_likes", "moment_comments", "moment_likes", "moment_media", "moments"):
        op.drop_table(table)
    # PostgreSQL cannot drop a single enum value; the MOMENTS label is left in feature_flag_enum (harmless).
