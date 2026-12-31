"""Bus (and shuttle, ferry, train) operators: terminals and timetabled departures.

A departure is sold through an ordinary listing whose units are seats, so booking, payment, tickets,
refunds, reviews and overbooking protection are the same as for everything else.
"""
from __future__ import annotations

import uuid
from datetime import time
from typing import Optional

from sqlalchemy import JSON, Boolean, ForeignKey, Integer, String, Time
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin, UUIDPKMixin


class Terminal(UUIDPKMixin, TimestampMixin, Base):
    __tablename__ = "terminals"

    business_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("businesses.id", ondelete="CASCADE"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    city: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    country: Mapped[str] = mapped_column(String(80), nullable=False)
    address: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)


class Departure(UUIDPKMixin, TimestampMixin, Base):
    __tablename__ = "departures"

    listing_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("listings.id", ondelete="CASCADE"), nullable=False, unique=True)
    business_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("businesses.id", ondelete="CASCADE"), nullable=False, index=True)
    origin_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("terminals.id", ondelete="RESTRICT"), nullable=False)
    destination_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("terminals.id", ondelete="RESTRICT"), nullable=False)
    departs_at: Mapped[time] = mapped_column(Time, nullable=False)                 # local time at the origin
    duration_minutes: Mapped[int] = mapped_column(Integer, nullable=False)
    weekdays: Mapped[list] = mapped_column(JSON, nullable=False)                   # 0 = Monday
    vehicle: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    luggage: Mapped[Optional[str]] = mapped_column(String(300), nullable=True)
    # The operator keeps seat counts current, so a request takes its seats at once.
    instant: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
