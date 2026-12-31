"""Search, pay, ticket, refund, review and payout, with a stand-in payment provider (RUN_DB_TESTS=1)."""
import asyncio
import hashlib
import hmac
import json
import os
import uuid
from datetime import date, timedelta

import pytest

pytestmark = pytest.mark.skipif(not os.getenv("RUN_DB_TESTS"), reason="needs a migrated test database")


def test_pay_cancel_refund_and_review(monkeypatch):
    import httpx

    from app.api.dependencies import get_current_user, get_current_user_or_guest
    from app.core.constants import UserStatus
    from app.core.security import create_access_token
    from app.db.models.business import Business
    from app.db.models.user import User
    from app.db.session import AsyncSessionLocal, engine
    from app.main import app
    from app.modules.business import payments as booking_payments
    from app.modules.payments import service as payment_service
    from app.providers.payments.mock_provider import MockPaymentProvider

    provider = MockPaymentProvider()
    monkeypatch.setattr(booking_payments, "get_payment_provider", lambda: provider)

    def person(name):
        tag = uuid.uuid4().hex[:10]
        return User(first_name=name, last_name="T", username=f"{name.lower()}{tag}"[:20], email=f"{tag}@example.com",
                    status=UserStatus.ACTIVE, is_active=True, wayva_id=f"W{tag}")

    async def run():
        async with AsyncSessionLocal() as db:
            owner, guest = person("Owner"), person("Guest")
            db.add_all([owner, guest])
            await db.commit()
        acting = {"user": owner}
        for dependency in (get_current_user, get_current_user_or_guest):
            app.dependency_overrides[dependency] = lambda: acting["user"]
        try:
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                def as_(user):
                    acting["user"] = user
                    client.headers["Authorization"] = f"Bearer {create_access_token(str(user.id))}"

                api, city = "/api/v1", f"City{uuid.uuid4().hex[:6]}"
                as_(owner)
                business = (await client.post(f"{api}/business", json={"name": f"Tours {city}", "kind": "tours", "city": city, "country": "Nigeria"})).json()
                listing = await client.post(f"{api}/business/{business['id']}/listings", json={
                    "title": "Canoe tour", "price_minor": 1_000_000, "price_unit": "person", "capacity": 6, "quantity": 1, "free_cancel_days": 2})
                assert listing.status_code == 201, listing.text
                assert (await client.get(f"{api}/marketplace/search", params={"city": city})).json()["results"] == []    # unverified
                async with AsyncSessionLocal() as db:
                    (await db.get(Business, uuid.UUID(business["id"]))).status = "approved"
                    await db.commit()
                (found,) = (await client.get(f"{api}/marketplace/search", params={"city": city, "guests": 2})).json()["results"]
                assert found["title"] == "Canoe tour"
                assert (await client.get(f"{api}/marketplace/search", params={"city": city, "max_price": 1})).json()["results"] == []

                async def book(days):
                    as_(guest)
                    made = await client.post(f"{api}/bookings", json={"listing_id": listing.json()["id"], "guests": 2,
                                                                     "start_date": str(date.today() + timedelta(days=days))})
                    assert made.status_code == 201, made.text
                    as_(owner)
                    assert (await client.post(f"{api}/business/bookings/{made.json()['id']}/action", json={"action": "accept"})).status_code == 200
                    as_(guest)
                    started = await client.post(f"{api}/marketplace/bookings/{made.json()['id']}/pay")
                    assert started.status_code == 200, started.text
                    return made.json()["id"], started.json()["reference"]

                async def mine(booking_id):
                    return next(b for b in (await client.get(f"{api}/bookings")).json() if b["id"] == booking_id)

                first, reference = await book(10)
                provider.set_transaction(reference, amount_minor=5, currency="NGN")          # wrong amount: not accepted
                await client.post(f"{api}/marketplace/payments/{reference}/verify")
                assert (await mine(first))["status"] == "awaiting_payment"

                first, reference = await book(12)
                provider.set_transaction(reference, amount_minor=2_000_000, currency="NGN")
                checked = await client.post(f"{api}/marketplace/payments/{reference}/verify")
                assert checked.json()["status"] == "paid", checked.text
                paid = await mine(first)
                assert paid["status"] == "confirmed" and len(paid["ticket_code"]) == 8, paid

                async with AsyncSessionLocal() as db:
                    owed = {str(r["business_id"]): r["amount_minor"] for r in await booking_payments.BookingPayments(db).owed()}
                assert owed[business["id"]] == 2_000_000 - 240_000           # total less 12% commission

                cancelled = await client.post(f"{api}/bookings/{first}/cancel")
                assert cancelled.status_code == 200 and cancelled.json()["payment_status"] == "refund_pending", cancelled.text
                assert provider.refunds[-1]["reference"] == reference
                async with AsyncSessionLocal() as db:
                    service = booking_payments.BookingPayments(db)
                    assert await service.refunded(reference) == "processed"
                    assert business["id"] not in {str(r["business_id"]) for r in await service.owed()}

                # Too late for a free cancellation: the booking is cancelled and no refund is sent.
                late, late_ref = await book(1)
                provider.set_transaction(late_ref, amount_minor=2_000_000, currency="NGN")
                await client.post(f"{api}/marketplace/payments/{late_ref}/verify")
                refunds = len(provider.refunds)
                assert (await client.post(f"{api}/bookings/{late}/cancel")).status_code == 200
                assert len(provider.refunds) == refunds

                done, done_ref = await book(20)
                provider.set_transaction(done_ref, amount_minor=2_000_000, currency="NGN")
                await client.post(f"{api}/marketplace/payments/{done_ref}/verify")
                review = f"{api}/marketplace/bookings/{done}/review"
                assert (await client.post(review, json={"rating": 5})).status_code in (400, 422)     # not completed yet
                as_(owner)
                finished = await client.post(f"{api}/business/bookings/{done}/action", json={"action": "complete"})
                assert finished.status_code == 200, finished.text
                as_(guest)
                assert (await client.post(review, json={"rating": 4, "text": "Lovely"})).status_code == 201
                assert (await client.post(review, json={"rating": 1})).status_code in (400, 422)
                (found,) = (await client.get(f"{api}/marketplace/search", params={"city": city})).json()["results"]
                assert (found["rating"], found["reviews"]) == (4.0, 1)
        finally:
            app.dependency_overrides.clear()
            await engine.dispose()

    asyncio.run(run())
