"""Suppliers on Tourwayva Business: organisations, their people, what they sell, and bookings."""
from __future__ import annotations

import uuid
from datetime import date
from typing import Optional

from sqlalchemy import JSON, BigInteger, Boolean, Date, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin, UUIDPKMixin


def _fk(target: str, *, ondelete: str = "CASCADE", nullable: bool = False, **kw):
    return mapped_column(UUID(as_uuid=True), ForeignKey(target, ondelete=ondelete), nullable=nullable, **kw)


class Business(UUIDPKMixin, TimestampMixin, Base):
    __tablename__ = "businesses"

    name: Mapped[str] = mapped_column(String(160), nullable=False)
    slug: Mapped[str] = mapped_column(String(180), nullable=False, unique=True, index=True)
    kind: Mapped[str] = mapped_column(String(20), nullable=False)          # stay | tours | transport | dining | other
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="draft", index=True)
    review_note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    city: Mapped[str] = mapped_column(String(120), nullable=False)
    country: Mapped[str] = mapped_column(String(80), nullable=False)
    address: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    phone: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    email: Mapped[Optional[str]] = mapped_column(String(254), nullable=True)
    website: Mapped[Optional[str]] = mapped_column(String(300), nullable=True)
    opening_hours: Mapped[Optional[str]] = mapped_column(String(300), nullable=True)
    amenities: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    logo_url: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    cover_url: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    video_url: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    registration_number: Mapped[Optional[str]] = mapped_column(String(60), nullable=True)
    document_url: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)   # private: owner and reviewers
    branches: Mapped[list] = mapped_column(JSON, nullable=False, default=list)


class BusinessMember(UUIDPKMixin, TimestampMixin, Base):
    __tablename__ = "business_members"
    __table_args__ = (UniqueConstraint("business_id", "user_id", name="uq_business_member"),)

    business_id: Mapped[uuid.UUID] = _fk("businesses.id", index=True)
    user_id: Mapped[uuid.UUID] = _fk("users.id", index=True)
    role: Mapped[str] = mapped_column(String(10), nullable=False)          # owner | manager | staff


class Listing(UUIDPKMixin, TimestampMixin, Base):
    __tablename__ = "listings"

    business_id: Mapped[uuid.UUID] = _fk("businesses.id", index=True)
    title: Mapped[str] = mapped_column(String(160), nullable=False)
    category: Mapped[str] = mapped_column(String(30), nullable=False, default="other")
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    price_minor: Mapped[int] = mapped_column(BigInteger, nullable=False)   # kobo, cents ...
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="NGN")
    price_unit: Mapped[str] = mapped_column(String(8), nullable=False)     # night | person | unit
    capacity: Mapped[int] = mapped_column(Integer, nullable=False, default=1)    # guests per unit
    quantity: Mapped[int] = mapped_column(Integer, nullable=False, default=1)    # units (rooms, seats) per day
    cancellation_policy: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    image_urls: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    closed_dates: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    # Full refund if the traveller cancels at least this many days ahead. NULL = no automatic refund.
    free_cancel_days: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)


class Booking(UUIDPKMixin, TimestampMixin, Base):
    __tablename__ = "bookings"

    reference: Mapped[str] = mapped_column(String(16), nullable=False, unique=True)
    listing_id: Mapped[uuid.UUID] = _fk("listings.id", ondelete="RESTRICT", index=True)
    business_id: Mapped[uuid.UUID] = _fk("businesses.id", ondelete="RESTRICT", index=True)
    customer_id: Mapped[Optional[uuid.UUID]] = _fk("users.id", ondelete="SET NULL", nullable=True, index=True)
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    end_date: Mapped[date] = mapped_column(Date, nullable=False)           # exclusive (check-out)
    guests: Mapped[int] = mapped_column(Integer, nullable=False)
    units: Mapped[int] = mapped_column(Integer, nullable=False)
    total_minor: Mapped[int] = mapped_column(BigInteger, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    commission_bps: Mapped[int] = mapped_column(Integer, nullable=False)   # fixed when booked
    commission_minor: Mapped[int] = mapped_column(BigInteger, nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, index=True)


class BookingEvent(UUIDPKMixin, TimestampMixin, Base):
    """Audit trail: who moved a booking where, and every message about it."""

    __tablename__ = "booking_events"

    booking_id: Mapped[uuid.UUID] = _fk("bookings.id", index=True)
    actor_id: Mapped[Optional[uuid.UUID]] = _fk("users.id", ondelete="SET NULL", nullable=True)
    kind: Mapped[str] = mapped_column(String(8), nullable=False)           # status | message
    from_business: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    text: Mapped[str] = mapped_column(String(1000), nullable=False)


class LedgerEntry(UUIDPKMixin, TimestampMixin, Base):
    """Append-only money record. Positive: owed to Tourwayva. Corrections are new rows, never edits."""

    __tablename__ = "ledger_entries"
    __table_args__ = (UniqueConstraint("booking_id", "kind", name="uq_ledger_booking_kind"),)

    booking_id: Mapped[uuid.UUID] = _fk("bookings.id", ondelete="RESTRICT", index=True)
    business_id: Mapped[uuid.UUID] = _fk("businesses.id", ondelete="RESTRICT", index=True)
    kind: Mapped[str] = mapped_column(String(32), nullable=False)          # commission, supplier_payable, payout:<ref>, *_reversal
    amount_minor: Mapped[int] = mapped_column(BigInteger, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)


class BookingPayment(UUIDPKMixin, TimestampMixin, Base):
    """One attempt to pay for a booking. Its status only changes on the payment provider's word."""

    __tablename__ = "booking_payments"

    booking_id: Mapped[uuid.UUID] = _fk("bookings.id", ondelete="RESTRICT", index=True)
    reference: Mapped[str] = mapped_column(String(40), nullable=False, unique=True)
    amount_minor: Mapped[int] = mapped_column(BigInteger, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    # pending | paid | failed | refund_due | refund_pending | refunded | disputed
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending", index=True)


class Review(UUIDPKMixin, TimestampMixin, Base):
    """Only someone whose booking was completed can review, once."""

    __tablename__ = "reviews"

    booking_id: Mapped[uuid.UUID] = _fk("bookings.id", unique=True)
    business_id: Mapped[uuid.UUID] = _fk("businesses.id", index=True)
    listing_id: Mapped[uuid.UUID] = _fk("listings.id", index=True)
    customer_id: Mapped[Optional[uuid.UUID]] = _fk("users.id", ondelete="SET NULL", nullable=True)
    rating: Mapped[int] = mapped_column(Integer, nullable=False)
    text: Mapped[Optional[str]] = mapped_column(String(1500), nullable=True)
    reply: Mapped[Optional[str]] = mapped_column(String(1000), nullable=True)
    hidden: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
