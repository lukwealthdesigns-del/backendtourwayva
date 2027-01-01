"""Business accounts, listings and bookings."""
from __future__ import annotations

import hashlib
import hmac
import secrets
import uuid
from datetime import date, datetime, timedelta, timezone
from typing import Optional

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.constants import NotificationType
from app.core.exceptions import ForbiddenError, NotFoundError, ValidationAppError
from app.core.logging import get_logger
from app.db.models.business import Booking, BookingEvent, Business, BookingPayment, BusinessMember, LedgerEntry, Listing, Review
from app.db.models.transport import Departure
from app.db.models.user import User
from app.modules.business import rules
from app.modules.business.schemas import BookingRequest, BookingResponse, BusinessBody, ListingBody

logger = get_logger(__name__)

RANK = {"staff": 1, "manager": 2, "owner": 3}
MAX_BUSINESSES_PER_PERSON = 10
MAX_LISTINGS = 200
# Changing what was verified sends the business back for review.
VERIFIED_FIELDS = ("name", "kind", "registration_number", "document_url", "country")


def ticket_code(booking: Booking) -> str:
    """Shown on the e-ticket; the supplier can check it against the reference. Cannot be guessed from the reference."""
    digest = hmac.new(settings.SECRET_KEY.encode(), f"ticket:{booking.id}".encode(), hashlib.sha256).hexdigest()
    return digest[:8].upper()


class BusinessService:
    def __init__(self, db: AsyncSession):
        self.db = db

    # -- access ---------------------------------------------------------------
    async def require(self, business_id: uuid.UUID, user_id: uuid.UUID, at_least: str = "staff") -> tuple[Business, str]:
        row = (await self.db.execute(
            select(Business, BusinessMember.role).join(BusinessMember, BusinessMember.business_id == Business.id)
            .where(Business.id == business_id, BusinessMember.user_id == user_id))).first()
        if row is None:
            raise NotFoundError("Business not found.")        # do not reveal that it exists
        if RANK[row[1]] < RANK[at_least]:
            raise ForbiddenError("Your role in this business does not allow that.")
        return row[0], row[1]

    # -- businesses -----------------------------------------------------------
    async def mine(self, user_id: uuid.UUID) -> list[tuple[Business, str]]:
        rows = await self.db.execute(
            select(Business, BusinessMember.role).join(BusinessMember, BusinessMember.business_id == Business.id)
            .where(BusinessMember.user_id == user_id).order_by(Business.created_at))
        return [(b, role) for b, role in rows.all()]

    async def create(self, user_id: uuid.UUID, payload: BusinessBody) -> Business:
        owned = await self.db.scalar(select(func.count()).select_from(BusinessMember)
                                     .where(BusinessMember.user_id == user_id, BusinessMember.role == "owner"))
        if owned >= MAX_BUSINESSES_PER_PERSON:
            raise ValidationAppError("You already have the most businesses one account can hold.")
        base = rules.slugify(payload.name)
        slug = base
        while await self.db.scalar(select(Business.id).where(Business.slug == slug)):
            slug = f"{base}-{secrets.token_hex(3)}"
        business = Business(slug=slug, status="pending", **payload.model_dump(mode="json"))
        self.db.add(business)
        await self.db.flush()
        self.db.add(BusinessMember(business_id=business.id, user_id=user_id, role="owner"))
        await self.db.commit()
        return business

    async def update(self, business_id: uuid.UUID, user_id: uuid.UUID, payload: BusinessBody) -> tuple[Business, str]:
        business, role = await self.require(business_id, user_id, "manager")
        if business.status == "suspended":
            raise ForbiddenError("This business is suspended. Contact support.")
        data = payload.model_dump(mode="json")
        changed_identity = any(getattr(business, f) != data[f] for f in VERIFIED_FIELDS)
        if changed_identity and role != "owner":
            raise ForbiddenError("Only the owner can change the verified details.")
        for key, value in data.items():
            setattr(business, key, value)
        if business.status == "rejected" or (changed_identity and business.status == "approved"):
            business.status, business.review_note = "pending", None
        await self.db.commit()
        return business, role

    # -- listings -------------------------------------------------------------
    async def listings(self, business_id: uuid.UUID, *, public: bool = False) -> list[Listing]:
        query = select(Listing).where(Listing.business_id == business_id).order_by(Listing.created_at)
        if public:
            query = query.where(Listing.active.is_(True))
        return list((await self.db.execute(query)).scalars())

    async def save_listing(self, business_id: uuid.UUID, user_id: uuid.UUID, payload: ListingBody,
                           listing_id: Optional[uuid.UUID] = None) -> Listing:
        await self.require(business_id, user_id, "manager")
        data = payload.model_dump(mode="json")
        if listing_id is None:
            if await self.db.scalar(select(func.count()).select_from(Listing).where(Listing.business_id == business_id)) >= MAX_LISTINGS:
                raise ValidationAppError("This business has the most listings it can hold.")
            listing = Listing(business_id=business_id, **data)
            self.db.add(listing)
        else:
            listing = await self.db.get(Listing, listing_id)
            if listing is None or listing.business_id != business_id:
                raise NotFoundError("Listing not found.")
            for key, value in data.items():
                setattr(listing, key, value)
        await self.db.commit()
        return listing

    # -- bookings -------------------------------------------------------------
    async def _taken(self, listing_id: uuid.UUID, start: date, end: date, exclude: Optional[uuid.UUID] = None):
        stale = datetime.now(timezone.utc) - timedelta(hours=rules.HOLD_HOURS)
        query = select(Booking.start_date, Booking.end_date, Booking.units).where(
            Booking.listing_id == listing_id, Booking.status.in_(rules.HOLDS_INVENTORY),
            or_(Booking.status != "awaiting_payment", Booking.updated_at > stale),
            Booking.start_date < end, Booking.end_date > start)
        if exclude:
            query = query.where(Booking.id != exclude)
        return [tuple(r) for r in (await self.db.execute(query)).all()]

    async def quote(self, payload: BookingRequest, *, lock: bool = False):
        """Every check a request must pass, and its price. Changes nothing."""
        listing = await self.db.get(Listing, payload.listing_id, with_for_update=lock)
        business = await self.db.get(Business, listing.business_id) if listing else None
        if listing is None or business is None or business.status != "approved" or not listing.active:
            raise NotFoundError("This is not available to book.")
        start = payload.start_date
        end = payload.end_date or start + timedelta(days=1)
        if start < date.today():
            raise ValidationAppError("Choose a date from today onwards.")
        if (end - start).days > 90:
            raise ValidationAppError("Bookings can be up to 90 nights.")
        closed = set(listing.closed_dates or [])
        if any((start + timedelta(days=n)).isoformat() in closed for n in range((end - start).days)):
            raise ValidationAppError("Closed on one of those dates.")
        if payload.guests > listing.capacity * payload.units:
            raise ValidationAppError("That is more guests than this can hold.")
        if not rules.fits(quantity=listing.quantity, taken=await self._taken(listing.id, start, end),
                          start=start, end=end, units=payload.units):
            raise ValidationAppError("Not enough availability for those dates.")
        departure = await self.db.scalar(select(Departure).where(Departure.listing_id == listing.id))
        if departure is not None:
            if start.weekday() not in departure.weekdays:
                raise ValidationAppError("There is no departure on that day of the week.")
            if start == date.today() and departure.departs_at <= datetime.now().time():
                raise ValidationAppError("That departure has already left today.")
            if payload.guests != payload.units:
                raise ValidationAppError("Book one seat for each passenger.")
        total = rules.total_minor(price_minor=listing.price_minor, price_unit=listing.price_unit,
                                  start=start, end=end, guests=payload.guests, units=payload.units)
        return listing, business, departure, start, end, total

    async def request_booking(self, customer: User, payload: BookingRequest) -> Booking:
        listing, business, departure, start, end, total = await self.quote(payload, lock=True)
        waiting = await self.db.scalar(select(func.count()).select_from(Booking).where(
            Booking.customer_id == customer.id, Booking.status == "pending_availability"))
        if waiting >= 20:
            raise ValidationAppError("You have many requests waiting for an answer. Cancel some first.")

        bps = rules.COMMISSION_BPS[business.kind]
        booking = Booking(
            reference="TW-" + secrets.token_hex(5).upper(), listing_id=listing.id, business_id=business.id,
            customer_id=customer.id, start_date=start, end_date=end, guests=payload.guests, units=payload.units,
            total_minor=total, currency=listing.currency, commission_bps=bps,
            commission_minor=rules.commission_minor(total, bps),
            # An operator that keeps seat counts current takes the seats at once (the listing is locked above).
            status="awaiting_payment" if departure is not None and departure.instant else "pending_availability")
        self.db.add(booking)
        await self.db.flush()
        self.db.add(BookingEvent(booking_id=booking.id, actor_id=customer.id, kind="status", text=booking.status))
        if payload.message and payload.message.strip():
            self.db.add(BookingEvent(booking_id=booking.id, actor_id=customer.id, kind="message", text=payload.message.strip()))
        title = listing.title
        await self.db.commit()
        owners = await self.db.execute(select(BusinessMember.user_id).where(BusinessMember.business_id == business.id))
        for (user_id,) in owners.all():
            await self._notify(user_id, "New booking request", f"{booking.reference}: {title}, {start.isoformat()}")
        await self.db.refresh(booking)
        return booking

    async def act(self, booking_id: uuid.UUID, user: User, action: str, note: Optional[str], *, as_business: bool) -> Booking:
        booking = await self._booking_for(booking_id, user.id, as_business=as_business)
        # Lock the listing first (same order as request_booking), then re-read the booking under its own lock.
        listing = await self.db.get(Listing, booking.listing_id, with_for_update=True)
        await self.db.refresh(booking, with_for_update=True)
        new = rules.next_status(action, "business" if as_business else "customer", booking.status)
        if new is None:
            raise ValidationAppError("That cannot be done to this booking now.")
        if new in rules.HOLDS_INVENTORY and booking.status not in rules.HOLDS_INVENTORY:
            if booking.start_date < date.today():
                raise ValidationAppError("The date for this request has passed.")
            if not rules.fits(quantity=listing.quantity, start=booking.start_date, end=booking.end_date, units=booking.units,
                              taken=await self._taken(listing.id, booking.start_date, booking.end_date, booking.id)):
                raise ValidationAppError("Accepting this would double-book those dates.")
        booking.status = new
        self.db.add(BookingEvent(booking_id=booking.id, actor_id=user.id, kind="status", from_business=as_business, text=new))
        if note and note.strip():
            self.db.add(BookingEvent(booking_id=booking.id, actor_id=user.id, kind="message", from_business=as_business, text=note.strip()))
        await self._post_ledger(booking)
        refund = None
        if new == "cancelled":
            refund = await self._mark_refund(booking, listing, as_business=as_business)
        await self.db.commit()
        if refund is not None:
            from app.modules.business.payments import BookingPayments

            await BookingPayments(self.db).send_refund(refund)
            await self.db.refresh(booking)
        if as_business and booking.customer_id:
            await self._notify(booking.customer_id, "Booking update", f"{booking.reference} is now {new.replace('_', ' ')}.")
            await self.db.refresh(booking)
        return booking

    async def _mark_refund(self, booking: Booking, listing: Listing, *, as_business: bool) -> Optional[BookingPayment]:
        """Decide, inside the cancelling transaction, whether money goes back."""
        payment = await self.db.scalar(select(BookingPayment).where(
            BookingPayment.booking_id == booking.id, BookingPayment.status == "paid").with_for_update())
        if payment is None:
            return None
        if not as_business and not rules.refund_on_customer_cancel(
                free_cancel_days=listing.free_cancel_days, start=booking.start_date, today=date.today()):
            return None
        payment.status = "refund_due"
        return payment

    async def _post_ledger(self, booking: Booking) -> None:
        """Commission is earned on confirmation and reversed if a confirmed booking is cancelled."""
        earned = await self.db.scalar(select(LedgerEntry.id).where(LedgerEntry.booking_id == booking.id, LedgerEntry.kind == "commission"))
        kind, amount = None, 0
        if booking.status == "confirmed" and not earned:
            kind, amount = "commission", booking.commission_minor
        elif booking.status == "cancelled" and earned:
            kind, amount = "commission_reversal", -booking.commission_minor
        if kind:
            self.db.add(LedgerEntry(booking_id=booking.id, business_id=booking.business_id, kind=kind,
                                    amount_minor=amount, currency=booking.currency))

    async def _booking_for(self, booking_id: uuid.UUID, user_id: uuid.UUID, *, as_business: bool) -> Booking:
        booking = await self.db.get(Booking, booking_id)
        if booking is None:
            raise NotFoundError("Booking not found.")
        if as_business:
            await self.require(booking.business_id, user_id, "staff")
        elif booking.customer_id != user_id:
            raise NotFoundError("Booking not found.")
        return booking

    async def events(self, booking_id: uuid.UUID, user_id: uuid.UUID, *, as_business: bool) -> list[BookingEvent]:
        await self._booking_for(booking_id, user_id, as_business=as_business)
        rows = await self.db.execute(select(BookingEvent).where(BookingEvent.booking_id == booking_id)
                                     .order_by(BookingEvent.created_at, BookingEvent.id))
        return list(rows.scalars())

    async def message(self, booking_id: uuid.UUID, user: User, text: str, *, as_business: bool) -> BookingEvent:
        booking = await self._booking_for(booking_id, user.id, as_business=as_business)
        event = BookingEvent(booking_id=booking.id, actor_id=user.id, kind="message", from_business=as_business, text=text)
        self.db.add(event)
        await self.db.commit()
        if as_business and booking.customer_id:
            await self._notify(booking.customer_id, "Message about your booking", f"{booking.reference}: {text[:120]}")
            await self.db.refresh(event)
        return event

    async def present(self, bookings: list[Booking], *, as_business: bool) -> list[BookingResponse]:
        if not bookings:
            return []
        ids = [b.id for b in bookings]
        payments: dict = {}
        for booking_id, state, reference in (await self.db.execute(
                select(BookingPayment.booking_id, BookingPayment.status, BookingPayment.reference)
                .where(BookingPayment.booking_id.in_(ids), BookingPayment.status != "pending").order_by(BookingPayment.updated_at))).all():
            payments[booking_id] = (state, reference)
        reviewed = set((await self.db.execute(select(Review.booking_id).where(Review.booking_id.in_(ids)))).scalars())
        cancel_days = dict((await self.db.execute(select(Listing.id, Listing.free_cancel_days).where(Listing.id.in_({b.listing_id for b in bookings})))).all())
        listings = dict((await self.db.execute(select(Listing.id, Listing.title).where(Listing.id.in_({b.listing_id for b in bookings})))).all())
        businesses = dict((await self.db.execute(select(Business.id, Business.name).where(Business.id.in_({b.business_id for b in bookings})))).all())
        people = {}
        if as_business:
            rows = await self.db.execute(select(User.id, User.first_name, User.email).where(User.id.in_({b.customer_id for b in bookings if b.customer_id})))
            people = {i: (name, email) for i, name, email in rows.all()}
        return [BookingResponse(
            id=b.id, reference=b.reference, status=b.status, listing_title=listings[b.listing_id], business_name=businesses[b.business_id],
            customer_name=people.get(b.customer_id, (None, None))[0], customer_email=people.get(b.customer_id, (None, None))[1],
            start_date=b.start_date, end_date=b.end_date, guests=b.guests, units=b.units, total_minor=b.total_minor, currency=b.currency,
            commission_minor=b.commission_minor if as_business else None,
            actions=self._actions(b, as_business, payments.get(b.id)),
            payment_status=payments.get(b.id, (None, None))[0], listing_id=b.listing_id,
            can_review=not as_business and b.status == "completed" and b.id not in reviewed,
            ticket_code=ticket_code(b) if b.status in ("confirmed", "in_progress", "completed") else None,
            free_cancel_until=(b.start_date - timedelta(days=cancel_days[b.listing_id])) if cancel_days.get(b.listing_id) is not None else None,
        ) for b in bookings]

    @staticmethod
    def _actions(booking: Booking, as_business: bool, payment) -> list[str]:
        actions = rules.allowed_actions("business" if as_business else "customer", booking.status)
        if not as_business and booking.status == "awaiting_payment":
            actions = ["pay", *actions]
        return actions

    async def bookings_for_business(self, business_id: uuid.UUID, user_id: uuid.UUID, status: Optional[str] = None) -> list[Booking]:
        await self.require(business_id, user_id)
        query = select(Booking).where(Booking.business_id == business_id).order_by(Booking.created_at.desc()).limit(200)
        if status:
            query = query.where(Booking.status == status)
        return list((await self.db.execute(query)).scalars())

    async def bookings_for_customer(self, user_id: uuid.UUID) -> list[Booking]:
        rows = await self.db.execute(select(Booking).where(Booking.customer_id == user_id).order_by(Booking.created_at.desc()).limit(200))
        return list(rows.scalars())

    async def summary(self, business_id: uuid.UUID, user_id: uuid.UUID) -> dict:
        await self.require(business_id, user_id)
        counts = dict((await self.db.execute(select(Booking.status, func.count()).where(Booking.business_id == business_id).group_by(Booking.status))).all())
        money = await self.db.execute(
            select(Booking.currency, func.sum(Booking.total_minor), func.sum(Booking.commission_minor))
            .where(Booking.business_id == business_id, or_(Booking.status == "confirmed", Booking.status == "in_progress", Booking.status == "completed"))
            .group_by(Booking.currency))
        return {"bookings": counts, "money": [{"currency": c, "booked_minor": int(t or 0), "commission_minor": int(m or 0)} for c, t, m in money.all()]}

    async def _notify(self, user_id: uuid.UUID, title: str, body: str) -> None:
        """A failed notification never undoes a booking."""
        from app.modules.notifications.service import NotificationService

        try:
            await NotificationService(self.db).notify(user_id=user_id, notification_type=NotificationType.SYSTEM_ANNOUNCEMENT, title=title, body=body)
        except Exception as exc:  # noqa: BLE001
            await self.db.rollback()
            logger.warning("booking_notification_failed", error=str(exc))
