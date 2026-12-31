"""
Paying for a booking through Paystack, and giving money back.

A booking is confirmed only from what Paystack says (verify call or signed webhook), never from the
browser. The money lands in Tourwayva's account; the ledger records what each supplier is owed
(total minus commission) and admins record the transfers they make to them.
"""
from __future__ import annotations

import secrets
import uuid
from datetime import date, datetime, timedelta, timezone
from typing import Optional

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import NotFoundError, PaymentProviderError, ProviderUnavailableError, ValidationAppError
from app.core.logging import get_logger
from app.db.models.business import Booking, BookingEvent, BookingPayment, LedgerEntry
from app.db.models.user import User
from app.modules.business import rules
from app.providers.payments.factory import get_payment_provider
from app.providers.payments.interface import PaymentProvider, VerifiedTransaction

logger = get_logger(__name__)
PREFIX = "bk_"


class BookingPayments:
    def __init__(self, db: AsyncSession, provider: Optional[PaymentProvider] = None):
        self.db = db
        self.provider = provider or get_payment_provider()

    async def checkout(self, booking_id: uuid.UUID, user: User) -> dict:
        booking = await self.db.get(Booking, booking_id, with_for_update=True)
        if booking is None or booking.customer_id != user.id:
            raise NotFoundError("Booking not found.")
        if booking.status != "awaiting_payment":
            raise ValidationAppError("This booking is not waiting for payment.")
        if booking.start_date < date.today() or booking.updated_at < datetime.now(timezone.utc) - timedelta(hours=rules.HOLD_HOURS):
            booking.status = "expired"
            self.db.add(BookingEvent(booking_id=booking.id, kind="status", text="expired"))
            await self.db.commit()
            raise ValidationAppError("The time to pay for this booking has passed. Please ask again.")
        if booking.currency not in settings.PAYSTACK_SUPPORTED_CURRENCIES:
            raise ValidationAppError(f"Online payment in {booking.currency} is not available yet. Arrange it with the business.")
        if booking.total_minor <= 0:
            raise ValidationAppError("There is nothing to pay.")
        reference = PREFIX + secrets.token_hex(12)
        self.db.add(BookingPayment(booking_id=booking.id, reference=reference, amount_minor=booking.total_minor, currency=booking.currency))
        email, amount, currency, code = user.email, booking.total_minor, booking.currency, booking.reference
        await self.db.commit()                      # recorded before the customer can possibly pay
        base = (settings.FRONTEND_URL or "").rstrip("/")
        session = await self.provider.initialize_transaction(
            email=email, amount_minor=amount, currency=currency, reference=reference,
            callback_url=f"{base}/app/bookings?reference={reference}" if base else None,
            metadata={"booking": code})
        return {"authorization_url": session.authorization_url, "reference": reference}

    async def verify(self, reference: str, user: User) -> str:
        payment = await self._by_reference(reference)
        booking = await self.db.get(Booking, payment.booking_id) if payment else None
        if payment is None or booking.customer_id != user.id:
            raise NotFoundError("Payment not found.")
        if payment.status == "pending":
            await self.apply(await self.provider.verify_transaction(reference))
        return (await self._by_reference(reference)).status

    async def _by_reference(self, reference: str, *, lock: bool = False) -> Optional[BookingPayment]:
        query = select(BookingPayment).where(BookingPayment.reference == reference)
        if lock:
            query = query.with_for_update().execution_options(populate_existing=True)
        return await self.db.scalar(query)

    async def apply(self, transaction: VerifiedTransaction) -> str:
        """Idempotent. Called by the webhook and by verify."""
        payment = await self._by_reference(transaction.reference)
        if payment is None:
            return "unmatched"
        booking = await self.db.get(Booking, payment.booking_id, with_for_update=True, populate_existing=True)
        payment = await self._by_reference(transaction.reference, lock=True)
        if payment.status not in ("pending", "failed"):
            await self.db.commit()
            return "processed"
        if transaction.status != "success":
            if transaction.status in ("failed", "reversed", "abandoned"):
                payment.status = "failed"
            await self.db.commit()
            return "processed"
        if transaction.amount_minor != payment.amount_minor or transaction.currency != payment.currency:
            payment.status = "failed"
            await self.db.commit()
            logger.error("booking_payment_amount_mismatch", reference=payment.reference)
            return "rejected"

        if booking.status != "awaiting_payment":
            # Paid twice, or after the booking was cancelled or taken: the money goes straight back.
            payment.status = "refund_due"
            await self.db.commit()
            await self.send_refund(payment)
            return "refunding"
        payment.status, booking.status = "paid", "confirmed"
        self.db.add(BookingEvent(booking_id=booking.id, kind="status", text="confirmed"))
        await self._ledger(booking, "commission", booking.commission_minor)
        await self._ledger(booking, "supplier_payable", booking.total_minor - booking.commission_minor)
        await self.db.commit()
        return "processed"

    async def _ledger(self, booking: Booking, kind: str, amount: int) -> None:
        if not await self.db.scalar(select(LedgerEntry.id).where(LedgerEntry.booking_id == booking.id, LedgerEntry.kind == kind)):
            self.db.add(LedgerEntry(booking_id=booking.id, business_id=booking.business_id, kind=kind,
                                    amount_minor=amount, currency=booking.currency))

    async def send_refund(self, payment: BookingPayment) -> None:
        """Ask Paystack once. A failure leaves it as refund_due for an admin to check, never silently lost."""
        reference, payment_id = payment.reference, payment.id
        try:
            await self.provider.refund_transaction(reference=reference, reason="Booking cancelled")
        except (PaymentProviderError, ProviderUnavailableError) as exc:
            logger.error("booking_refund_failed", reference=reference, error=str(exc))
            return
        row = await self.db.get(BookingPayment, payment_id, with_for_update=True, populate_existing=True)
        if row.status == "refund_due":
            row.status = "refund_pending"
        await self.db.commit()

    async def refunded(self, reference: str) -> str:
        payment = await self._by_reference(reference, lock=True)
        if payment is None:
            return "unmatched"
        payment.status = "refunded"
        booking = await self.db.get(Booking, payment.booking_id)
        earned = dict((await self.db.execute(select(LedgerEntry.kind, LedgerEntry.amount_minor).where(LedgerEntry.booking_id == booking.id))).all())
        # A refunded duplicate payment of a live booking reverses nothing.
        if booking.status in ("cancelled", "expired"):
            for kind in ("commission", "supplier_payable"):
                if kind in earned:
                    await self._ledger(booking, f"{kind}_reversal", -earned[kind])
        await self.db.commit()
        return "processed"

    async def set_status(self, reference: str, status: str) -> str:
        payment = await self._by_reference(reference, lock=True)
        if payment is None:
            return "unmatched"
        payment.status = status
        await self.db.commit()
        return "processed"

    async def owed(self) -> list[dict]:
        """What each supplier is still owed, per currency."""
        rows = await self.db.execute(
            select(LedgerEntry.business_id, LedgerEntry.currency, func.sum(LedgerEntry.amount_minor))
            .where(LedgerEntry.kind.like("supplier_payable%") | LedgerEntry.kind.like("payout%"))
            .group_by(LedgerEntry.business_id, LedgerEntry.currency))
        return [{"business_id": b, "currency": c, "amount_minor": int(a)} for b, c, a in rows.all() if a]
