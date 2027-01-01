"""Travellers' guides to places: practical notes with photos."""
from __future__ import annotations

import uuid
from typing import Optional

from sqlalchemy import JSON, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin, UUIDPKMixin


def _fk(target: str, *, ondelete: str = "CASCADE", nullable: bool = False, **kw):
    return mapped_column(UUID(as_uuid=True), ForeignKey(target, ondelete=ondelete), nullable=nullable, **kw)


class Guide(UUIDPKMixin, TimestampMixin, Base):
    __tablename__ = "guides"

    author_id: Mapped[uuid.UUID] = _fk("users.id", index=True)
    title: Mapped[str] = mapped_column(String(140), nullable=False)
    place: Mapped[str] = mapped_column(String(160), nullable=False, index=True)
    category: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    summary: Mapped[str] = mapped_column(String(600), nullable=False)
    tips: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    food: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    places: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    images: Mapped[list] = mapped_column(JSON, nullable=False, default=list)      # [{public_id, version}]
    listing_id: Mapped[Optional[uuid.UUID]] = _fk("listings.id", ondelete="SET NULL", nullable=True)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="pending", index=True)   # pending | published | held | removed
    like_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    view_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class GuideLike(UUIDPKMixin, TimestampMixin, Base):
    __tablename__ = "guide_likes"
    __table_args__ = (UniqueConstraint("guide_id", "user_id", name="uq_guide_like"),)
    guide_id: Mapped[uuid.UUID] = _fk("guides.id", index=True)
    user_id: Mapped[uuid.UUID] = _fk("users.id")


class GuideView(UUIDPKMixin, TimestampMixin, Base):
    __tablename__ = "guide_views"
    __table_args__ = (UniqueConstraint("guide_id", "user_id", name="uq_guide_view"),)
    guide_id: Mapped[uuid.UUID] = _fk("guides.id", index=True)
    user_id: Mapped[uuid.UUID] = _fk("users.id")


class GuideReport(UUIDPKMixin, TimestampMixin, Base):
    __tablename__ = "guide_reports"
    __table_args__ = (UniqueConstraint("guide_id", "user_id", name="uq_guide_report"),)
    guide_id: Mapped[uuid.UUID] = _fk("guides.id", index=True)
    user_id: Mapped[uuid.UUID] = _fk("users.id")
    reason: Mapped[str] = mapped_column(String(300), nullable=False)
