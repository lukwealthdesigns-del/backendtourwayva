"""The refresh token lives in an HttpOnly cookie when the web app asks for it (RUN_DB_TESTS=1)."""
import asyncio
import os
import uuid

import pytest

pytestmark = pytest.mark.skipif(not os.getenv("RUN_DB_TESTS"), reason="needs a migrated test database")


def test_sign_in_refresh_and_sign_out_with_a_cookie(monkeypatch):
    import httpx

    from app.core.config import settings
    from app.core.constants import UserStatus
    from app.core.security import hash_password
    from app.db.models.user import User
    from app.db.session import AsyncSessionLocal, engine
    from app.main import app

    monkeypatch.setattr(settings, "AUTH_COOKIE_ENABLED", True)
    monkeypatch.setattr(settings, "ENVIRONMENT", "testing")

    async def run():
        tag = uuid.uuid4().hex[:10]
        password = "A-long-password-91!"
        async with AsyncSessionLocal() as db:
            db.add(User(first_name="Coo", last_name="Kie", username=f"coo{tag}", email=f"{tag}@example.com", wayva_id=f"W{tag}",
                        password_hash=hash_password(password), status=UserStatus.ACTIVE, is_active=True))
            await db.commit()
        try:
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test",
                                         headers={"X-Auth-Cookie": "1"}) as client:
                signed = await client.post("/api/v1/auth/login", json={"identifier": f"{tag}@example.com", "password": password})
                assert signed.status_code == 200, signed.text
                assert signed.json()["tokens"]["refresh_token"] == "cookie"
                assert "HttpOnly" in signed.headers["set-cookie"]
                first = client.cookies["tw_refresh"]

                renewed = await client.post("/api/v1/auth/refresh", json={"refresh_token": "cookie"})
                assert renewed.status_code == 200, renewed.text
                assert renewed.json()["refresh_token"] == "cookie" and client.cookies["tw_refresh"] != first

                out = await client.post("/api/v1/auth/logout", json={"refresh_token": "cookie"})
                assert out.status_code == 200 and "Max-Age=0" in out.headers["set-cookie"]
                gone = await client.post("/api/v1/auth/refresh", json={"refresh_token": "cookie"})
                assert gone.status_code in (401, 422), gone.text
        finally:
            await engine.dispose()

    asyncio.run(run())
