"""Operator timetable to traveller ticket (RUN_DB_TESTS=1)."""
import asyncio
import os
import uuid
from datetime import date, timedelta

import pytest

pytestmark = pytest.mark.skipif(not os.getenv("RUN_DB_TESTS"), reason="needs a migrated test database")


def test_timetable_search_book_and_manifest():
    import httpx

    from app.api.dependencies import get_current_user, get_current_user_or_guest
    from app.core.constants import UserStatus
    from app.core.security import create_access_token
    from app.db.models.business import Business
    from app.db.models.user import User
    from app.db.session import AsyncSessionLocal, engine
    from app.main import app

    def person(name):
        tag = uuid.uuid4().hex[:10]
        return User(first_name=name, last_name="T", username=f"{name.lower()}{tag}"[:20], email=f"{tag}@example.com",
                    status=UserStatus.ACTIVE, is_active=True, wayva_id=f"W{tag}")

    async def run():
        async with AsyncSessionLocal() as db:
            owner, rider = person("Owner"), person("Rider")
            db.add_all([owner, rider])
            await db.commit()
        acting = {"user": owner}
        for dependency in (get_current_user, get_current_user_or_guest):
            app.dependency_overrides[dependency] = lambda: acting["user"]
        try:
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                def as_(user):
                    acting["user"] = user
                    client.headers["Authorization"] = f"Bearer {create_access_token(str(user.id))}"

                api, tag = "/api/v1", uuid.uuid4().hex[:6]
                as_(owner)
                op = (await client.post(f"{api}/business", json={"name": f"Line {tag}", "kind": "transport", "city": "Ibadan", "country": "Nigeria"})).json()
                async with AsyncSessionLocal() as db:
                    (await db.get(Business, uuid.UUID(op["id"]))).status = "approved"
                    await db.commit()
                base = f"{api}/transport/operators/{op['id']}"
                a = await client.post(f"{base}/terminals", json={"name": "Challenge", "city": f"Ib{tag}", "country": "Nigeria"})
                b = await client.post(f"{base}/terminals", json={"name": "Jibowu", "city": f"La{tag}", "country": "Nigeria"})
                assert a.status_code == b.status_code == 201, a.text
                body = {"origin_id": a.json()["id"], "destination_id": b.json()["id"], "departs_at": "07:30", "duration_minutes": 180,
                        "weekdays": [0, 1, 2, 3, 4, 5, 6], "fare_minor": 500000, "seats": 2, "instant": True}
                made = await client.post(f"{base}/departures", json=body)
                assert made.status_code == 201 and made.json()["title"].endswith("07:30"), made.text
                changed = await client.put(f"{base}/departures/{made.json()['id']}", json={**body, "fare_minor": 600000})
                assert changed.status_code == 200 and changed.json()["listing_id"] == made.json()["listing_id"], changed.text

                day = date.today() + timedelta(days=3)
                search = {"origin": f"ib{tag}", "destination": f"la{tag}", "on": str(day), "passengers": 2}
                (journey,) = (await client.get(f"{api}/transport/journeys", params=search)).json()["journeys"]
                assert journey["totals"][0]["amount_minor"] == 1_200_000 and journey["minutes"] == 180

                as_(rider)
                assert (await client.get(f"{base}/departures")).status_code == 404
                request = {"listing_id": journey["legs"][0]["listing_id"], "start_date": str(day), "guests": 2, "units": 2}
                wrong = await client.post(f"{api}/bookings", json={**request, "units": 1})
                assert wrong.status_code in (400, 422), wrong.text
                booked = await client.post(f"{api}/bookings", json=request)
                assert booked.status_code == 201 and booked.json()["status"] == "awaiting_payment", booked.text
                assert (await client.get(f"{api}/transport/journeys", params=search)).json()["journeys"] == []     # both seats taken

                as_(owner)
                (row,) = (await client.get(f"{base}/manifest", params={"on": str(day)})).json()["departures"]
                assert (row["booked"], row["seats"], row["passengers"][0]["seats"]) == (2, 2, 2)
        finally:
            app.dependency_overrides.clear()
            await engine.dispose()

    asyncio.run(run())
