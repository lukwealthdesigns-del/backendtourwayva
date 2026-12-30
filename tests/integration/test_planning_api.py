"""Reordering, optimising and checklists on a real database (RUN_DB_TESTS=1)."""
import asyncio
import os
import uuid
from datetime import date, timedelta

import pytest

pytestmark = pytest.mark.skipif(not os.getenv("RUN_DB_TESTS"), reason="needs a migrated test database")


def test_reorder_optimise_and_checklist():
    import httpx

    from app.api.dependencies import get_current_user, get_current_user_or_guest
    from app.core.constants import UserStatus
    from app.db.models.user import User
    from app.db.session import AsyncSessionLocal, engine
    from app.main import app

    def person(name):
        tag = uuid.uuid4().hex[:10]
        return User(first_name=name, last_name="Test", username=f"{name.lower()}{tag}"[:20], email=f"{tag}@example.com",
                    status=UserStatus.ACTIVE, is_active=True, wayva_id=f"W{tag}")

    async def run():
        async with AsyncSessionLocal() as db:
            ada, eve = person("Ada"), person("Eve")
            db.add_all([ada, eve])
            await db.commit()
        acting = {"user": ada}
        for dependency in (get_current_user, get_current_user_or_guest):
            app.dependency_overrides[dependency] = lambda: acting["user"]
        try:
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                trip = await client.post("/api/v1/trips", json={
                    "title": "Lagos", "origin": "Ibadan", "destination": "Lagos", "travelers": 1,
                    "start_date": str(date.today() + timedelta(days=5)), "end_date": str(date.today() + timedelta(days=5))})
                assert trip.status_code == 201, trip.text
                trip_id = trip.json()["id"]
                days = (await client.get(f"/api/v1/trips/{trip_id}/itinerary")).json()
                if not days:        # days are created by generation; add one directly
                    from app.db.models.trip import TripDay
                    async with AsyncSessionLocal() as db:
                        db.add(TripDay(trip_id=uuid.UUID(trip_id), day_number=1, date=date.today() + timedelta(days=5)))
                        await db.commit()
                    days = (await client.get(f"/api/v1/trips/{trip_id}/itinerary")).json()
                day_id = days[0]["id"]

                ids = []
                for title, lon in (("far", 3.45), ("near", 3.35), ("mid", 3.40)):
                    made = await client.post(f"/api/v1/trips/days/{day_id}/items", json={
                        "item_type": "activity", "title": title, "latitude": 6.45, "longitude": lon})
                    assert made.status_code == 201, made.text
                    ids.append(made.json()["id"])

                better = (await client.get(f"/api/v1/trips/days/{day_id}/optimised-order")).json()
                assert better["changed"] and better["after_km"] < better["before_km"], better

                done = await client.put(f"/api/v1/trips/days/{day_id}/order", json={"item_ids": better["item_ids"]})
                assert done.status_code == 200, done.text
                after = (await client.get(f"/api/v1/trips/{trip_id}/itinerary")).json()[0]["items"]
                assert [i["id"] for i in sorted(after, key=lambda i: i["sort_order"])] == better["item_ids"]
                stale = await client.put(f"/api/v1/trips/days/{day_id}/order", json={"item_ids": ids[:2]})
                assert stale.status_code in (400, 422)

                base = f"/api/v1/trips/{trip_id}/checklist"
                line = await client.post(base, json={"title": " Passport ", "kind": "packing"})
                assert line.status_code == 201 and line.json()["title"] == "Passport", line.text
                ticked = await client.patch(f"/api/v1/trips/checklist/{line.json()['id']}", json={"done": True})
                assert ticked.status_code == 200 and ticked.json()["done"], ticked.text
                assert len((await client.get(base)).json()) == 1

                ferry = await client.post(f"/api/v1/trips/days/{day_id}/items", json={
                    "item_type": "transport", "category": "ferry", "title": "Boat", "image_url": "https://example.com/b.jpg"})
                assert ferry.status_code == 201 and ferry.json()["category"] == "ferry", ferry.text

                sections = f"/api/v1/trips/{trip_id}/sections"
                part = await client.post(sections, json={"title": "Ideas", "notes": "Sunset spot"})
                assert part.status_code == 201, part.text
                changed = await client.put(f"/api/v1/trips/sections/{part.json()['id']}", json={"title": "Plans"})
                assert changed.status_code == 200 and changed.json()["title"] == "Plans", changed.text

                saved = await client.patch(f"/api/v1/trips/{trip_id}", json={"details": {"children": 1, "stops": ["Accra"]}})
                assert saved.status_code == 200 and saved.json()["details"]["stops"] == ["Accra"], saved.text

                acting["user"] = eve
                assert (await client.get(base)).status_code == 403
                assert (await client.get(sections)).status_code == 403
                assert (await client.delete(f"/api/v1/trips/checklist/{line.json()['id']}")).status_code == 403
                assert (await client.get(f"/api/v1/trips/days/{day_id}/optimised-order")).status_code == 403
        finally:
            app.dependency_overrides.clear()
            await engine.dispose()

    asyncio.run(run())
