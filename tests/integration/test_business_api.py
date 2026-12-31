"""Register, verify, list, book, accept and cancel, end to end (RUN_DB_TESTS=1)."""
import asyncio
import os
import uuid
from datetime import date, timedelta

import pytest

pytestmark = pytest.mark.skipif(not os.getenv("RUN_DB_TESTS"), reason="needs a migrated test database")


def test_business_journey():
    import httpx
    from sqlalchemy import select

    from app.api.dependencies import get_current_user, get_current_user_or_guest
    from app.core.constants import UserStatus
    from app.core.security import create_access_token
    from app.db.models.business import Business, LedgerEntry
    from app.db.models.user import User
    from app.db.session import AsyncSessionLocal, engine
    from app.main import app

    def person(name):
        tag = uuid.uuid4().hex[:10]
        return User(first_name=name, last_name="T", username=f"{name.lower()}{tag}"[:20], email=f"{tag}@example.com",
                    status=UserStatus.ACTIVE, is_active=True, wayva_id=f"W{tag}")

    async def run():
        async with AsyncSessionLocal() as db:
            owner, guest, other = person("Owner"), person("Guest"), person("Other")
            db.add_all([owner, guest, other])
            await db.commit()
        acting = {"user": owner}
        for dependency in (get_current_user, get_current_user_or_guest):
            app.dependency_overrides[dependency] = lambda: acting["user"]

        def as_(user):
            acting["user"] = user
            client.headers["Authorization"] = f"Bearer {create_access_token(str(user.id))}"      # per-user rate limits read it

        try:
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                api = "/api/v1"
                as_(owner)
                made = await client.post(f"{api}/business", json={"name": f"Beach Inn {uuid.uuid4().hex[:6]}", "kind": "stay", "city": "Lagos", "country": "Nigeria"})
                assert made.status_code == 201 and made.json()["status"] == "pending", made.text
                business = made.json()
                base = f"{api}/business/{business['id']}"
                listing = await client.post(f"{base}/listings", json={"title": "Sea room", "price_minor": 5_000_000, "price_unit": "night", "capacity": 2, "quantity": 1})
                assert listing.status_code == 201, listing.text

                start = date.today() + timedelta(days=20)
                request = {"listing_id": listing.json()["id"], "start_date": str(start), "end_date": str(start + timedelta(days=2)), "guests": 2}
                assert (await client.get(f"{api}/storefronts/{business['slug']}")).status_code == 404      # not yet verified
                as_(guest)
                assert (await client.post(f"{api}/bookings", json=request)).status_code == 404

                # Admin review is permission-gated; the decision itself is applied here directly.
                assert (await client.get(f"{api}/admin/businesses")).status_code == 403
                async with AsyncSessionLocal() as db:
                    row = await db.get(Business, uuid.UUID(business["id"]))
                    row.status = "approved"
                    await db.commit()

                shop = await client.get(f"{api}/storefronts/{business['slug']}")
                assert shop.status_code == 200 and len(shop.json()["listings"]) == 1 and "document_url" not in shop.json()["business"]
                first = await client.post(f"{api}/bookings", json=request)
                assert first.status_code == 201 and first.json()["total_minor"] == 10_000_000, first.text
                assert first.json()["commission_minor"] is None and first.json()["status"] == "pending_availability"
                as_(other)
                second = await client.post(f"{api}/bookings", json=request)      # a request does not hold the room
                assert second.status_code == 201, second.text
                assert (await client.get(f"{base}/bookings")).status_code == 404
                assert (await client.post(f"{api}/bookings/{first.json()['id']}/cancel")).status_code == 404

                as_(owner)
                queue = (await client.get(f"{base}/bookings")).json()
                assert len(queue) == 2 and queue[0]["customer_email"]
                accepted = await client.post(f"{api}/business/bookings/{first.json()['id']}/action", json={"action": "accept"})
                assert accepted.status_code == 200 and accepted.json()["status"] == "awaiting_payment", accepted.text
                clash = await client.post(f"{api}/business/bookings/{second.json()['id']}/action", json={"action": "accept"})
                assert clash.status_code in (400, 422) and "double-book" in clash.text, clash.text
                declined = await client.post(f"{api}/business/bookings/{second.json()['id']}/action", json={"action": "decline", "note": "Full"})
                assert declined.status_code == 200, declined.text
                confirmed = await client.post(f"{api}/business/bookings/{first.json()['id']}/action", json={"action": "confirm"})
                assert confirmed.status_code == 200 and confirmed.json()["commission_minor"] == 500_000, confirmed.text
                said = await client.post(f"{api}/business/bookings/{first.json()['id']}/messages", json={"text": "See you soon"})
                assert said.status_code == 201, said.text

                as_(guest)
                gone = await client.post(f"{api}/bookings/{first.json()['id']}/cancel")
                assert gone.status_code == 200 and gone.json()["status"] == "cancelled", gone.text
                async with AsyncSessionLocal() as db:
                    entries = (await db.execute(select(LedgerEntry.amount_minor).where(LedgerEntry.booking_id == uuid.UUID(first.json()["id"])))).scalars().all()
                assert sorted(entries) == [-500_000, 500_000]

                as_(owner)
                added = await client.post(f"{base}/members", json={"email": other.email, "role": "staff"})
                assert added.status_code == 204, added.text
                as_(other)
                assert (await client.get(f"{base}/bookings")).status_code == 200
                assert (await client.post(f"{base}/listings", json={"title": "Nope", "price_minor": 1, "price_unit": "unit"})).status_code == 403
        finally:
            app.dependency_overrides.clear()
            await engine.dispose()

    asyncio.run(run())
