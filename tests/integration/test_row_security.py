"""Row-level security, enforced. Needs an ordinary (non-superuser) database role: RUN_RLS_TESTS=1."""
import asyncio
import os
import uuid
from datetime import date, datetime, timedelta, timezone

import pytest

pytestmark = pytest.mark.skipif(not os.getenv("RUN_RLS_TESTS"), reason="needs a migrated database and a non-superuser role")


def test_one_person_cannot_see_anothers_rows_and_invitations_still_work(monkeypatch):
    import httpx
    from sqlalchemy import select

    from app.api.dependencies import get_current_user, get_current_user_or_guest
    from app.core.config import settings
    from app.core.constants import TripStatus, UserStatus
    from app.db.models.trip import Trip
    from app.db.models.user import User
    from app.db.rls import set_rls_user, system_access
    from app.db.session import AsyncSessionLocal, engine, get_db
    from app.main import app
    from fastapi import Depends

    monkeypatch.setattr(settings, "RLS_ENFORCE", True)

    from app.modules.entitlements.service import EntitlementService

    async def allowed(self, *args, **kwargs):      # plan limits are not what this test is about
        return True

    for name in ("has_feature", "require_feature", "require"):
        if hasattr(EntitlementService, name):
            monkeypatch.setattr(EntitlementService, name, allowed)

    def person(name):
        tag = uuid.uuid4().hex[:10]
        return User(first_name=name, last_name="Test", username=f"{name.lower()}{tag}"[:20], email=f"{tag}@example.com",
                    status=UserStatus.ACTIVE, is_active=True, wayva_id=f"W{tag}")

    async def run():
        async with AsyncSessionLocal() as db:
            ada, bo = person("Ada"), person("Bo")
            db.add_all([ada, bo])
            await db.commit()
        acting = {"user": ada}

        async def signed_in(db=Depends(get_db)):
            await set_rls_user(db, acting["user"].id)
            return acting["user"]

        for dependency in (get_current_user, get_current_user_or_guest):
            app.dependency_overrides[dependency] = signed_in
        try:
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                made = await client.post("/api/v1/trips", json={
                    "title": "Accra", "origin": "Lagos", "destination": "Accra", "travelers": 2,
                    "start_date": str(date.today() + timedelta(days=10)), "end_date": str(date.today() + timedelta(days=12))})
                assert made.status_code == 201, made.text
                trip_id = made.json()["id"]

                # The database itself hides the trip from someone else, even with no WHERE clause, and after a commit.
                async with AsyncSessionLocal() as db:
                    await set_rls_user(db, bo.id)
                    for _ in range(2):
                        assert (await db.execute(select(Trip.id).where(Trip.id == uuid.UUID(trip_id)))).first() is None
                        await db.commit()
                    async with system_access(db):
                        assert (await db.execute(select(Trip.id).where(Trip.id == uuid.UUID(trip_id)))).first()
                    assert (await db.execute(select(Trip.id).where(Trip.id == uuid.UUID(trip_id)))).first() is None

                invited = await client.post(f"/api/v1/trips/{trip_id}/invitations", json={"recipient_email": bo.email, "role": "editor"})
                assert invited.status_code == 201, invited.text
                acting["user"] = bo
                mine = await client.get("/api/v1/invitations/me")
                assert mine.status_code == 200 and len(mine.json()) == 1, mine.text
                token = invited.json().get("token") or mine.json()[0].get("token")
                accepted = await client.post(f"/api/v1/invitations/{token}/accept")
                assert accepted.status_code == 200, accepted.text
                assert (await client.get(f"/api/v1/trips/{trip_id}")).status_code == 200
                cost = await client.post(f"/api/v1/trips/{trip_id}/costs", json={"category": "food", "amount": 5, "currency": "USD"})
                assert cost.status_code == 201, cost.text
        finally:
            app.dependency_overrides.clear()
            await engine.dispose()

    asyncio.run(run())
