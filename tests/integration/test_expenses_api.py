"""Group expenses through the real API and a real database. Set RUN_DB_TESTS=1 with DATABASE_URL pointing at a
migrated, disposable database to run (CI does)."""
import asyncio
import os
import uuid
from datetime import date, datetime, timedelta, timezone

import pytest

pytestmark = pytest.mark.skipif(not os.getenv("RUN_DB_TESTS"), reason="needs a migrated test database")


def test_split_a_cost_and_settle_up():
    import httpx

    from app.api.dependencies import get_current_user, get_current_user_or_guest
    from app.core.constants import TripMemberRole, TripStatus, UserStatus
    from app.db.models.trip import Trip, TripMember
    from app.db.models.user import User
    from app.db.session import AsyncSessionLocal, engine
    from app.main import app

    def person(name):
        tag = uuid.uuid4().hex[:10]
        return User(first_name=name, last_name="Test", username=f"{name.lower()}{tag}"[:20], email=f"{tag}@example.com",
                    status=UserStatus.ACTIVE, is_active=True, wayva_id=f"W{tag}")

    async def run():
        async with AsyncSessionLocal() as db:
            ada, bo, outsider = person("Ada"), person("Bo"), person("Eve")
            db.add_all([ada, bo, outsider])
            await db.flush()
            trip = Trip(owner_id=ada.id, title="Accra", origin="Lagos", destination="Accra", travelers=2,
                        start_date=date.today() + timedelta(days=10), end_date=date.today() + timedelta(days=12),
                        status=TripStatus.DRAFT)
            db.add(trip)
            await db.flush()
            now = datetime.now(timezone.utc)
            db.add_all([TripMember(trip_id=trip.id, user_id=ada.id, role=TripMemberRole.OWNER, joined_at=now),
                        TripMember(trip_id=trip.id, user_id=bo.id, role=TripMemberRole.VIEWER, joined_at=now)])
            await db.commit()
        acting = {"user": ada}
        for dependency in (get_current_user, get_current_user_or_guest):
            app.dependency_overrides[dependency] = lambda: acting["user"]
        try:
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                base = f"/api/v1/trips/{trip.id}/costs"
                body = {"category": "food", "amount": 25.01, "currency": "usd"}
                made = await client.post(base, json={**body, "split_between": [str(ada.id), str(bo.id)]})
                assert made.status_code == 201, made.text
                assert made.json()["paid_by"] == str(ada.id)

                bad = await client.post(base, json={**body, "split_between": [str(outsider.id)]})
                assert bad.status_code in (400, 422), bad.text

                unshared = await client.post(base, json=body)
                assert unshared.status_code == 201 and unshared.json()["split_between"] is None

                result = (await client.get(f"{base}/balances")).json()
                (usd,) = result["currencies"]
                (repay,) = usd["repayments"]
                assert (repay["from_user_id"], repay["to_user_id"]) == (str(bo.id), str(ada.id))
                assert repay["amount"] in (12.5, 12.51)
                assert [p["name"] for p in result["people"]] == ["Ada", "Bo"]

                acting["user"] = outsider
                assert (await client.get(f"{base}/balances")).status_code == 403
        finally:
            app.dependency_overrides.clear()
            await engine.dispose()

    asyncio.run(run())
