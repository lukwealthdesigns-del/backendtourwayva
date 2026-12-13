
"""
Moments: short videos and photos people post about their trips, with likes, comments, follows and views.

Media bytes never pass through this API: the client uploads straight to Cloudinary with a server-signed request, then
registers the finished upload. Only the Cloudinary `public_id` is stored; delivery URLs (sizes, blurred previews, video
frames for safety checks) are derived at read time, so the look can change without touching rows.

Visibility is decided by `status` (pending -> published | held | removed) and `sensitivity` (none | sensitive | blocked).
Nothing is shown to anyone but its author until the safety check has passed.
"""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Optional

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import ARRAY, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin, UUIDPKMixin


_USER_FK = "users.id"


class Moment(UUIDPKMixin, TimestampMixin, Base):
    __tablename__ = "moments"

    __table_args__ = (
        Index("ix_moments_feed", "status", "visibility", "published_at"),
        Index("ix_moments_author_published", "author_id", "published_at"),
        Index("ix_moments_tags", "hashtags", postgresql_using="gin"),
    )

    # ------------------------------------------------------------------
    # Ownership
    # ------------------------------------------------------------------

    author_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(_USER_FK, ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    # ------------------------------------------------------------------
    # Moment content
    # ------------------------------------------------------------------

    caption: Mapped[Optional[str]] = mapped_column(
        String(2200),
        nullable=True,
    )

    hashtags: Mapped[list[str]] = mapped_column(
        ARRAY(String(40)),
        nullable=False,
        default=list,
        server_default="{}",
    )

    language: Mapped[Optional[str]] = mapped_column(
        String(10),
        nullable=True,
    )

    # ------------------------------------------------------------------
    # Location and travel information
    # ------------------------------------------------------------------

    place_name: Mapped[Optional[str]] = mapped_column(
        String(160),
        nullable=True,
    )

    place_lat: Mapped[Optional[float]] = mapped_column(
        Float,
        nullable=True,
    )

    place_lng: Mapped[Optional[float]] = mapped_column(
        Float,
        nullable=True,
    )

    destination: Mapped[Optional[str]] = mapped_column(
        String(160),
        nullable=True,
    )

    country_code: Mapped[Optional[str]] = mapped_column(
        String(2),
        nullable=True,
    )

    trip_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("trips.id", ondelete="SET NULL"),
        nullable=True,
    )

    # ------------------------------------------------------------------
    # Moment visibility and moderation
    # ------------------------------------------------------------------

    visibility: Mapped[str] = mapped_column(
        String(10),
        default="public",
        server_default="public",
        nullable=False,
    )  # public | followers | private

    allow_comments: Mapped[bool] = mapped_column(
        Boolean,
        default=True,
        server_default="true",
        nullable=False,
    )

    status: Mapped[str] = mapped_column(
        String(10),
        default="pending",
        server_default="pending",
        nullable=False,
    )  # pending | published | held | removed

    sensitivity: Mapped[str] = mapped_column(
        String(10),
        default="none",
        server_default="none",
        nullable=False,
    )  # none | sensitive | blocked

    sensitive_labels: Mapped[list[str]] = mapped_column(
        ARRAY(String(30)),
        nullable=False,
        default=list,
        server_default="{}",
    )

    moderation: Mapped[Optional[dict]] = mapped_column(
        JSON,
        nullable=True,
    )

    moderated_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    published_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    # ------------------------------------------------------------------
    # Moment duration
    # ------------------------------------------------------------------

    duration_s: Mapped[Optional[float]] = mapped_column(
        Float,
        nullable=True,
    )

    # ------------------------------------------------------------------
    # Moment sound / background music
    #
    # Supports:
    # 1. Uploaded sound stored in Cloudinary.
    # 2. Online sound supplied through a URL.
    #
    # Only the Cloudinary public_id is stored for uploaded sound.
    # Delivery URLs can be generated when serializing the Moment.
    # ------------------------------------------------------------------

    sound_public_id: Mapped[Optional[str]] = mapped_column(
        String(255),
        nullable=True,
    )

    sound_url: Mapped[Optional[str]] = mapped_column(
        String(600),
        nullable=True,
    )

    sound_title: Mapped[Optional[str]] = mapped_column(
        String(160),
        nullable=True,
    )

    sound_source: Mapped[Optional[str]] = mapped_column(
        String(12),
        nullable=True,
    )  # upload | online

    sound_start_s: Mapped[float] = mapped_column(
        Float,
        nullable=False,
        default=0,
        server_default="0",
    )

    sound_volume: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=100,
        server_default="100",
    )

    # ------------------------------------------------------------------
    # Engagement counters
    # ------------------------------------------------------------------

    like_count: Mapped[int] = mapped_column(
        Integer,
        default=0,
        server_default="0",
        nullable=False,
    )

    comment_count: Mapped[int] = mapped_column(
        Integer,
        default=0,
        server_default="0",
        nullable=False,
    )

    view_count: Mapped[int] = mapped_column(
        Integer,
        default=0,
        server_default="0",
        nullable=False,
    )

    share_count: Mapped[int] = mapped_column(
        Integer,
        default=0,
        server_default="0",
        nullable=False,
    )


class MomentMedia(UUIDPKMixin, TimestampMixin, Base):
    __tablename__ = "moment_media"

    __table_args__ = (
        UniqueConstraint(
            "moment_id",
            "position",
            name="uq_moment_media_position",
        ),
    )

    moment_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("moments.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    position: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
    )

    kind: Mapped[str] = mapped_column(
        String(8),
        nullable=False,
    )  # image | video

    public_id: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
    )

    version: Mapped[Optional[int]] = mapped_column(
        Integer,
        nullable=True,
    )

    width: Mapped[Optional[int]] = mapped_column(
        Integer,
        nullable=True,
    )

    height: Mapped[Optional[int]] = mapped_column(
        Integer,
        nullable=True,
    )

    duration_s: Mapped[Optional[float]] = mapped_column(
        Float,
        nullable=True,
    )

    bytes_size: Mapped[Optional[int]] = mapped_column(
        Integer,
        nullable=True,
    )

    edits: Mapped[Optional[dict]] = mapped_column(
        JSON,
        nullable=True,
    )  # non-destructive edits: filter, trim, mute, cover frame


class MomentLike(UUIDPKMixin, Base):
    __tablename__ = "moment_likes"

    __table_args__ = (
        UniqueConstraint(
            "moment_id",
            "user_id",
            name="uq_moment_like",
        ),
    )

    moment_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("moments.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(_USER_FK, ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )


class MomentComment(UUIDPKMixin, TimestampMixin, Base):
    __tablename__ = "moment_comments"

    __table_args__ = (
        Index(
            "ix_moment_comments_thread",
            "moment_id",
            "parent_id",
            "created_at",
        ),
    )

    moment_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("moments.id", ondelete="CASCADE"),
        nullable=False,
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(_USER_FK, ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    parent_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("moment_comments.id", ondelete="CASCADE"),
        nullable=True,
    )

    kind: Mapped[str] = mapped_column(
        String(6),
        nullable=False,
        default="text",
    )  # text | voice | gif

    body: Mapped[Optional[str]] = mapped_column(
        String(1000),
        nullable=True,
    )

    # Retained for compatibility with existing comment sound functionality.
    sound_public_id: Mapped[Optional[str]] = mapped_column(
        String(255),
        nullable=True,
    )

    sound_url: Mapped[Optional[str]] = mapped_column(
        String(600),
        nullable=True,
    )

    sound_title: Mapped[Optional[str]] = mapped_column(
        String(160),
        nullable=True,
    )

    sound_source: Mapped[Optional[str]] = mapped_column(
        String(12),
        nullable=True,
    )  # upload | online

    sound_start_s: Mapped[float] = mapped_column(
        Float,
        nullable=False,
        server_default="0",
    )

    sound_volume: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        server_default="100",
    )

    # Voice comment audio
    audio_public_id: Mapped[Optional[str]] = mapped_column(
        String(255),
        nullable=True,
    )

    audio_duration_s: Mapped[Optional[float]] = mapped_column(
        Float,
        nullable=True,
    )

    # GIF comment
    gif_id: Mapped[Optional[str]] = mapped_column(
        String(64),
        nullable=True,
    )

    gif_url: Mapped[Optional[str]] = mapped_column(
        String(500),
        nullable=True,
    )

    status: Mapped[str] = mapped_column(
        String(8),
        nullable=False,
        default="visible",
        server_default="visible",
    )  # visible | held | removed

    like_count: Mapped[int] = mapped_column(
        Integer,
        default=0,
        server_default="0",
        nullable=False,
    )

    reply_count: Mapped[int] = mapped_column(
        Integer,
        default=0,
        server_default="0",
        nullable=False,
    )


class MomentCommentLike(UUIDPKMixin, Base):
    __tablename__ = "moment_comment_likes"

    __table_args__ = (
        UniqueConstraint(
            "comment_id",
            "user_id",
            name="uq_moment_comment_like",
        ),
    )

    comment_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("moment_comments.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(_USER_FK, ondelete="CASCADE"),
        nullable=False,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )


class UserFollow(UUIDPKMixin, Base):
    __tablename__ = "user_follows"

    __table_args__ = (
        UniqueConstraint(
            "follower_id",
            "followee_id",
            name="uq_user_follow",
        ),
    )

    follower_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(_USER_FK, ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    followee_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(_USER_FK, ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )


class UserBlock(UUIDPKMixin, Base):
    __tablename__ = "user_blocks"

    __table_args__ = (
        UniqueConstraint(
            "blocker_id",
            "blocked_id",
            name="uq_user_block",
        ),
    )

    blocker_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(_USER_FK, ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    blocked_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(_USER_FK, ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )


class MomentView(UUIDPKMixin, Base):
    """Append-only watch events: the raw signal behind view counts and recommendation profiles."""

    __tablename__ = "moment_views"

    __table_args__ = (
        Index(
            "ix_moment_views_viewer_time",
            "viewer_id",
            "created_at",
        ),
    )

    moment_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("moments.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    viewer_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(_USER_FK, ondelete="CASCADE"),
        nullable=False,
    )

    watched_ms: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
    )

    completed: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default="false",
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )


class MomentInterest(UUIDPKMixin, Base):
    """What a person tends to engage with. Drives the For You feed."""

    __tablename__ = "moment_interests"

    __table_args__ = (
        UniqueConstraint(
            "user_id",
            "kind",
            "key",
            name="uq_moment_interest",
        ),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(_USER_FK, ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    kind: Mapped[str] = mapped_column(
        String(12),
        nullable=False,
    )  # tag | destination | author

    key: Mapped[str] = mapped_column(
        String(80),
        nullable=False,
    )

    weight: Mapped[float] = mapped_column(
        Float,
        nullable=False,
        default=0.0,
    )

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )


class MomentReport(UUIDPKMixin, TimestampMixin, Base):
    __tablename__ = "moment_reports"

    moment_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("moments.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )

    comment_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("moment_comments.id", ondelete="CASCADE"),
        nullable=True,
    )

    reporter_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(_USER_FK, ondelete="CASCADE"),
        nullable=False,
    )

    reason: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
    )

    details: Mapped[Optional[str]] = mapped_column(
        String(500),
        nullable=True,
    )

    status: Mapped[str] = mapped_column(
        String(12),
        default="open",
        server_default="open",
        nullable=False,
        index=True,
    )  # open | actioned | dismissed

    resolved_by: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(_USER_FK, ondelete="SET NULL"),
        nullable=True,
    )

    resolved_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )


class MomentFavorite(UUIDPKMixin, Base):
    """A moment saved to a user's private favourites."""

    __tablename__ = "moment_favorites"

    __table_args__ = (
        UniqueConstraint(
            "moment_id",
            "user_id",
            name="uq_moment_favorite",
        ),
    )

    moment_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("moments.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(_USER_FK, ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )


class ProfileVisit(UUIDPKMixin, Base):
    """
    One row per (profile, visitor).
    last_visit_at is refreshed on a return visit.
    """

    __tablename__ = "profile_visits"

    __table_args__ = (
        UniqueConstraint(
            "profile_id",
            "visitor_id",
            name="uq_profile_visit",
        ),
    )

    profile_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(_USER_FK, ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    visitor_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(_USER_FK, ondelete="CASCADE"),
        nullable=False,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    last_visit_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
