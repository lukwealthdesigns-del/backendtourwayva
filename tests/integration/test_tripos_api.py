"""Alerts are sent once, to every member; quiet hours and consent are saved (RUN_DB_TESTS=1)."""
import asyncio
import os
import uuid
from datetime import date, timedelta
from types import SimpleNamespace as NS

import pytest

pytestmark = pytest.mark.skipif(not os.getenv("RUN_DB_TESTS"), reason="needs a migrated test database")


def test_alerts_bookings_and_preferences():
    import httpx
    from sqlalchemy import select

    from app.api.dependencies import get_current_user, get_current_user_or_guest
    from app.core.constants import UserStatus
    from app.core.security import create_access_token
    from app.db.models.notification import Notification
    from app.db.models.user import User
    from app.db.session import AsyncSessionLocal, engine
    from app.main import app
    from app.modules.trips.alerts import TripAlerts

    class Flights:
        async def get_status(self, *, flight_iata, flight_date=None):
            return {"flight_iata": flight_iata, "flight_date": flight_date, "status": "cancelled", "departure": {}}

    class Weather:
        async def get_forecast(self, lat, lon, days):
            return NS(days=[NS(date=date.today().isoformat(), condition="Thunderstorm")])

    async def run():
        tag = uuid.uuid4().hex[:10]
        async with AsyncSessionLocal() as db:
            user = User(first_name="Ada", last_name="T", username=f"ada{tag}", email=f"{tag}@example.com",
                        status=UserStatus.ACTIVE, is_active=True, wayva_id=f"W{tag}")
            db.add(user)
            await db.commit()
        for dependency in (get_current_user, get_current_user_or_guest):
            app.dependency_overrides[dependency] = lambda: user
        try:
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test",
                                         headers={"Authorization": f"Bearer {create_access_token(str(user.id))}"}) as client:
                trip = (await client.post("/api/v1/trips", json={"title": "London", "origin": "Lagos", "destination": "London", "travelers": 1,
                        "start_date": str(date.today()), "end_date": str(date.today() + timedelta(days=1))})).json()
                day = (await client.get(f"/api/v1/trips/{trip['id']}/itinerary")).json()
                if not day:
                    from app.db.models.trip import TripDay
                    async with AsyncSessionLocal() as db:
                        db.add(TripDay(trip_id=uuid.UUID(trip["id"]), day_number=1, date=date.today()))
                        await db.commit()
                    day = (await client.get(f"/api/v1/trips/{trip['id']}/itinerary")).json()
                made = await client.post(f"/api/v1/trips/days/{day[0]['id']}/items", json={
                    "item_type": "flight", "title": "BA75 to London", "latitude": 51.5, "longitude": -0.1})
                assert made.status_code == 201, made.text
                assert (await client.get(f"/api/v1/trips/{trip['id']}/bookings")).json() == []

                for expected in (2, 0):          # a cancellation and a storm, then nothing new
                    async with AsyncSessionLocal() as db:
                        service = TripAlerts(db, flights=Flights(), weather=Weather())
                        sent = await service._trip(uuid.UUID(trip["id"]), "London", date.today())
                    assert sent == expected
                async with AsyncSessionLocal() as db:
                    bodies = (await db.execute(select(Notification.body).where(Notification.user_id == user.id))).scalars().all()
                assert any("BA75" in b for b in bodies) and any("Thunderstorm" in b for b in bodies), bodies

                prefs = {"email_enabled": True, "in_app_enabled": True, "push_enabled": True}
                saved = await client.put("/api/v1/notifications/preferences",
                                         json={**prefs, "quiet_start": 22, "quiet_end": 7, "timezone": "Africa/Lagos", "marketing_consent": True})
                assert saved.status_code == 200 and saved.json()["quiet_start"] == 22 and saved.json()["marketing_consent"], saved.text
                kept = await client.put("/api/v1/notifications/preferences", json=prefs)
                assert kept.json()["quiet_start"] == 22, kept.text
        finally:
            app.dependency_overrides.clear()
            await engine.dispose()

    asyncio.run(run())
