"""The Companion prepares a booking without making it, and memory controls work (RUN_DB_TESTS=1)."""
import asyncio
import os
import uuid
from datetime import date, timedelta

import pytest

pytestmark = pytest.mark.skipif(not os.getenv("RUN_DB_TESTS"), reason="needs a migrated test database")


def test_prepare_then_approve_and_control_memory():
    import httpx
    from sqlalchemy import func, select

    from app.api.dependencies import get_current_user, get_current_user_or_guest
    from app.core.constants import UserStatus
    from app.core.security import create_access_token
    from app.db.models.business import Booking, Business, Listing
    from app.db.models.user import User
    from app.db.session import AsyncSessionLocal, engine
    from app.main import app
    from app.modules.companion.tools import ToolExecutionContext, execute_tool

    async def run():
        tag = uuid.uuid4().hex[:8]
        async with AsyncSessionLocal() as db:
            user = User(first_name="Ada", last_name="T", username=f"ada{tag}", email=f"{tag}@example.com",
                        status=UserStatus.ACTIVE, is_active=True, wayva_id=f"W{tag}")
            shop = Business(name=f"Inn {tag}", slug=f"inn-{tag}", kind="stay", status="approved", city=f"Town{tag}", country="Nigeria", amenities=[], branches=[])
            db.add_all([user, shop])
            await db.flush()
            room = Listing(business_id=shop.id, title="Garden room", price_minor=2_000_000, price_unit="night", capacity=2, quantity=1, image_urls=[], closed_dates=[])
            db.add(room)
            await db.commit()
        start = date.today() + timedelta(days=15)
        try:
            async with AsyncSessionLocal() as db:
                ctx = ToolExecutionContext(db=db, user=await db.get(User, user.id), conversation_id=uuid.uuid4())
                found = await execute_tool("search_marketplace", {"city": f"Town{tag}"}, ctx)
                assert found["results"][0]["title"] == "Garden room", found
                made = await execute_tool("prepare_booking", {"listing_id": str(room.id), "start_date": str(start),
                                          "end_date": str(start + timedelta(days=2)), "guests": 2}, ctx)
                assert made["prepared"]["total_minor"] == 4_000_000, made
                assert ctx.collected["bookings"][0]["listing_id"] == str(room.id)
                assert "error" in await execute_tool("prepare_booking", {"listing_id": str(room.id), "start_date": str(start), "guests": 9}, ctx)
                assert await db.scalar(select(func.count()).select_from(Booking).where(Booking.customer_id == user.id)) == 0

            for dependency in (get_current_user, get_current_user_or_guest):
                from fastapi import Depends
                from app.db.session import get_db

                async def signed_in(db=Depends(get_db)):
                    return await db.get(User, user.id)

                app.dependency_overrides[dependency] = signed_in
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test",
                                         headers={"Authorization": f"Bearer {create_access_token(str(user.id))}"}) as client:
                card = ctx.collected["bookings"][0]
                approved = await client.post("/api/v1/bookings", json={k: card[k] for k in ("listing_id", "start_date", "end_date", "guests", "units")})
                assert approved.status_code == 201 and approved.json()["status"] == "pending_availability", approved.text

                assert (await client.get("/api/v1/memory/settings")).json() == {"learning": True}
                assert (await client.put("/api/v1/memory/settings", json={"learning": False})).status_code == 200
                assert (await client.get("/api/v1/memory/settings")).json() == {"learning": False}
                assert (await client.delete("/api/v1/memory")).status_code == 204
        finally:
            app.dependency_overrides.clear()
            await engine.dispose()

    asyncio.run(run())
