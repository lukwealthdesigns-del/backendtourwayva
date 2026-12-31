"""Group places through the API, and the price script against a stand-in Paystack (RUN_DB_TESTS=1)."""
import asyncio
import importlib.util
import os
import pathlib
import uuid
from datetime import date, timedelta

import pytest

pytestmark = pytest.mark.skipif(not os.getenv("RUN_DB_TESTS"), reason="needs a migrated test database")


def test_group_places():
    import httpx

    from app.api.dependencies import get_current_user, get_current_user_or_guest
    from app.core.constants import UserStatus
    from app.db.models.user import User
    from app.db.session import AsyncSessionLocal, engine
    from app.main import app

    def person(name):
        tag = uuid.uuid4().hex[:10]
        return User(first_name=name, last_name="T", username=f"{name.lower()}{tag}"[:20], email=f"{tag}@example.com",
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
                trip = await client.post("/api/v1/trips", json={"title": "Accra", "origin": "Lagos", "destination": "Accra",
                    "travelers": 1, "start_date": str(date.today() + timedelta(days=9)), "end_date": str(date.today() + timedelta(days=10))})
                base = f"/api/v1/trips/{trip.json()['id']}/shared-places"
                body = {"name": "Labadi Beach", "latitude": 5.56, "longitude": -0.15}
                made = await client.post(base, json=body)
                assert made.status_code == 201 and made.json()["mine"], made.text
                assert (await client.post(base, json=body)).status_code in (400, 422)
                assert [p["name"] for p in (await client.get(base)).json()] == ["Labadi Beach"]
                acting["user"] = eve
                assert (await client.get(base)).status_code == 403
                assert (await client.delete(f"{base}/{made.json()['id']}")).status_code == 403
                acting["user"] = ada
                assert (await client.delete(f"{base}/{made.json()['id']}")).status_code == 204
                assert (await client.get(base)).json() == []
        finally:
            app.dependency_overrides.clear()
            await engine.dispose()

    asyncio.run(run())


def test_price_script_creates_matching_plans_once(monkeypatch):
    import httpx

    path = pathlib.Path(__file__).parents[2] / "scripts" / "set_test_prices.py"
    spec = importlib.util.spec_from_file_location("set_test_prices", path)
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
    suffix = uuid.uuid4().hex[:6]
    monkeypatch.setattr(script, "PLANS", [(f"{s}-{suffix}", f"{n} {suffix}", a, i, f) for s, n, a, i, f in script.PLANS])
    monkeypatch.setattr(script.settings, "PAYSTACK_SECRET_KEY", "sk_test_x")
    remote: list[dict] = []

    def paystack(request):
        import json
        if request.method == "GET":
            return httpx.Response(200, json={"data": remote})
        row = {**json.loads(request.content), "plan_code": f"PLN_{suffix}{len(remote)}"}
        remote.append(row)
        return httpx.Response(201, json={"data": row})

    real = httpx.AsyncClient
    monkeypatch.setattr(script.httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(paystack), **kw))
    asyncio.run(script.main(True, []))
    asyncio.run(script.main(True, []))
    assert len(remote) == 4 and {r["amount"] for r in remote} == {250000, 2500000, 750000, 7500000}
