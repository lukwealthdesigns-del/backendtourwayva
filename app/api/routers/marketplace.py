"""Finding, paying for and reviewing what verified businesses offer."""
from __future__ import annotations

import uuid
from datetime import date, timedelta
from typing import Literal, Optional

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_current_user, rate_limit, require_admin_permission
from app.core.exceptions import NotFoundError, ValidationAppError
from app.db.models.business import Booking, BookingPayment, Business, LedgerEntry, Listing, Review
from app.db.models.user import User
from app.db.session import get_db
from app.modules.business import rules
from app.modules.business.payments import BookingPayments
from app.modules.business.schemas import PayoutRequest, ReviewBody, ReviewReply
from app.modules.business.service import BusinessService

router = APIRouter(prefix="/marketplace", tags=["marketplace"])
admin_router = APIRouter(prefix="/admin/marketplace", tags=["admin"])


def _like(text: str) -> str:
    return "%" + text.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


@router.get("/search", dependencies=[Depends(rate_limit(bucket="market:search", max_requests=120, window_seconds=600))])
async def search(
    q: Optional[str] = Query(default=None, max_length=120),
    city: Optional[str] = Query(default=None, max_length=120),
    kind: Optional[Literal["stay", "tours", "transport", "dining", "other"]] = None,
    max_price: Optional[float] = Query(default=None, ge=0),
    on: Optional[date] = None,
    guests: int = Query(default=1, ge=1, le=500),
    sort: Literal["rating", "price"] = "rating",
    db: AsyncSession = Depends(get_db),
):
    ratings = (select(Review.listing_id, func.avg(Review.rating).label("rating"), func.count().label("reviews"))
               .where(Review.hidden.is_(False)).group_by(Review.listing_id).subquery())
    query = (select(Listing, Business, ratings.c.rating, ratings.c.reviews)
             .join(Business, Business.id == Listing.business_id)
             .outerjoin(ratings, ratings.c.listing_id == Listing.id)
             .where(Business.status == "approved", Listing.active.is_(True), Listing.capacity * Listing.quantity >= guests))
    if q and q.strip():
        query = query.where(or_(Listing.title.ilike(_like(q)), Listing.description.ilike(_like(q)), Business.name.ilike(_like(q))))
    if city and city.strip():
        query = query.where(or_(Business.city.ilike(_like(city)), Business.country.ilike(_like(city))))
    if kind:
        query = query.where(Business.kind == kind)
    if max_price is not None:
        query = query.where(Listing.price_minor <= int(max_price * 100))
    order = Listing.price_minor.asc() if sort == "price" else ratings.c.rating.desc().nulls_last()
    rows = (await db.execute(query.order_by(order, Listing.created_at).limit(60))).all()

    service = BusinessService(db)
    results = []
    for listing, business, rating, reviews in rows:
        if on is not None:
            end = on + timedelta(days=1)
            if on.isoformat() in (listing.closed_dates or []) or not rules.fits(
                    quantity=listing.quantity, taken=await service._taken(listing.id, on, end), start=on, end=end, units=1):
                continue
        results.append({
            "listing_id": listing.id, "title": listing.title, "price_minor": listing.price_minor, "currency": listing.currency,
            "price_unit": listing.price_unit, "image_url": (listing.image_urls or [None])[0], "free_cancel_days": listing.free_cancel_days,
            "business_name": business.name, "slug": business.slug, "city": business.city, "kind": business.kind,
            "rating": round(float(rating), 1) if rating is not None else None, "reviews": reviews or 0,
        })
    return {"results": results}


@router.get("/listings/{listing_id}/reviews")
async def reviews(listing_id: uuid.UUID, db: AsyncSession = Depends(get_db)):
    rows = await db.execute(select(Review, User.first_name).outerjoin(User, User.id == Review.customer_id)
                            .where(Review.listing_id == listing_id, Review.hidden.is_(False)).order_by(Review.created_at.desc()).limit(50))
    return [{"id": r.id, "rating": r.rating, "text": r.text, "reply": r.reply, "name": name or "Traveller", "date": r.created_at} for r, name in rows.all()]


@router.post("/bookings/{booking_id}/pay",
             dependencies=[Depends(rate_limit(bucket="market:pay", max_requests=20, window_seconds=3600, per="user"))])
async def pay(booking_id: uuid.UUID, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    return await BookingPayments(db).checkout(booking_id, user)


@router.post("/payments/{reference}/verify",
             dependencies=[Depends(rate_limit(bucket="market:verify", max_requests=60, window_seconds=3600, per="user"))])
async def verify(reference: str, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    return {"status": await BookingPayments(db).verify(reference, user)}


@router.post("/bookings/{booking_id}/review", status_code=status.HTTP_201_CREATED)
async def add_review(booking_id: uuid.UUID, payload: ReviewBody, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    booking = await db.get(Booking, booking_id, with_for_update=True)
    if booking is None or booking.customer_id != user.id:
        raise NotFoundError("Booking not found.")
    if booking.status != "completed":
        raise ValidationAppError("You can review after your booking is completed.")
    if await db.scalar(select(Review.id).where(Review.booking_id == booking.id)):
        raise ValidationAppError("You have already reviewed this booking.")
    db.add(Review(booking_id=booking.id, business_id=booking.business_id, listing_id=booking.listing_id,
                  customer_id=user.id, rating=payload.rating, text=(payload.text or "").strip() or None))
    await db.commit()
    return {"ok": True}


@router.post("/reviews/{review_id}/reply")
async def reply(review_id: uuid.UUID, payload: ReviewReply, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    review = await db.get(Review, review_id)
    if review is None:
        raise NotFoundError("Review not found.")
    await BusinessService(db).require(review.business_id, user.id, "manager")
    review.reply = payload.reply.strip()
    await db.commit()
    return {"ok": True}


# -- admin: money owed, payouts, refunds that need a person, review moderation -------
@admin_router.get("/money", dependencies=[Depends(require_admin_permission("payments:view"))])
async def money(db: AsyncSession = Depends(get_db)):
    owed = await BookingPayments(db).owed()
    names = dict((await db.execute(select(Business.id, Business.name))).all()) if owed else {}
    attention = await db.execute(
        select(BookingPayment.id, BookingPayment.reference, BookingPayment.status, BookingPayment.amount_minor, BookingPayment.currency,
               Booking.reference.label("booking"))
        .join(Booking, Booking.id == BookingPayment.booking_id)
        .where(BookingPayment.status.in_(("refund_due", "disputed"))).limit(200))
    return {"owed": [{**row, "business_name": names.get(row["business_id"])} for row in owed],
            "attention": [dict(r._mapping) for r in attention.all()]}


@admin_router.post("/businesses/{business_id}/payouts", dependencies=[Depends(require_admin_permission("payments:refund"))])
async def record_payout(business_id: uuid.UUID, payload: PayoutRequest, db: AsyncSession = Depends(get_db)):
    """Records a transfer already made outside the app. It does not move money."""
    business = await db.get(Business, business_id, with_for_update=True)
    if business is None:
        raise NotFoundError("Business not found.")
    due = next((r["amount_minor"] for r in await BookingPayments(db).owed()
                if r["business_id"] == business_id and r["currency"] == payload.currency), 0)
    if payload.amount_minor > due:
        raise ValidationAppError("That is more than is owed.")
    booking_id = await db.scalar(select(LedgerEntry.booking_id).where(
        LedgerEntry.business_id == business_id, LedgerEntry.currency == payload.currency, LedgerEntry.kind == "supplier_payable",
        LedgerEntry.booking_id.not_in(select(LedgerEntry.booking_id).where(LedgerEntry.kind == f"payout:{payload.transfer_reference}"))).limit(1))
    if booking_id is None or await db.scalar(select(LedgerEntry.id).where(LedgerEntry.kind == f"payout:{payload.transfer_reference}")):
        raise ValidationAppError("That transfer reference is already recorded.")
    db.add(LedgerEntry(booking_id=booking_id, business_id=business_id, kind=f"payout:{payload.transfer_reference}",
                       amount_minor=-payload.amount_minor, currency=payload.currency))
    await db.commit()
    return {"ok": True}


@admin_router.post("/reviews/{review_id}/hide", dependencies=[Depends(require_admin_permission("business:review"))])
async def hide_review(review_id: uuid.UUID, db: AsyncSession = Depends(get_db)):
    review = await db.get(Review, review_id)
    if review is None:
        raise NotFoundError("Review not found.")
    review.hidden = True
    await db.commit()
    return {"ok": True}
