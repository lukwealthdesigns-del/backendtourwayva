"""Two-factor sign-in end to end on a real database (RUN_DB_TESTS=1)."""
import asyncio
import os
import time
import uuid

import pytest

pytestmark = pytest.mark.skipif(not os.getenv("RUN_DB_TESTS"), reason="needs a migrated test database")


def test_password_alone_is_not_enough_once_two_factor_is_on():
    import httpx

    from app.core.constants import UserStatus
    from app.core.security import hash_password
    from app.db.models.user import User
    from app.db.session import AsyncSessionLocal, engine
    from app.main import app
    from app.modules.auth import mfa

    async def run():
        tag = uuid.uuid4().hex[:10]
        email, password = f"{tag}@example.com", "A-long-password-91!"
        async with AsyncSessionLocal() as db:
            db.add(User(first_name="Tee", last_name="Fa", username=f"tee{tag}", email=email, wayva_id=f"W{tag}",
                        password_hash=hash_password(password), status=UserStatus.ACTIVE, is_active=True))
            await db.commit()
        try:
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                signin = {"identifier": email, "password": password}
                first = await client.post("/api/v1/auth/login", json=signin)
                assert first.status_code == 200, first.text
                old = {"Authorization": f"Bearer {first.json()['tokens']['access_token']}"}

                setup = await client.post("/api/v1/auth/2fa/setup", headers=old)
                assert setup.status_code == 200, setup.text
                secret = setup.json()["secret"]
                step = int(time.time() // 30)
                on = await client.post("/api/v1/auth/2fa/enable", headers=old, json={"code": mfa.code_at(secret, step - 1)})
                assert on.status_code == 200, on.text

                alone = await client.post("/api/v1/auth/login", json=signin)
                assert alone.status_code == 401 and alone.json()["error_code"] == "mfa_required"
                wrong = await client.post("/api/v1/auth/login", json={**signin, "totp_code": "abcdef-abcdef"})
                assert wrong.status_code == 401 and wrong.json()["details"]["invalid_code"]
                good = await client.post("/api/v1/auth/login", json={**signin, "totp_code": mfa.code_at(secret, step)})
                assert good.status_code == 200, good.text
                recovery = await client.post("/api/v1/auth/login", json={**signin, "totp_code": on.json()["recovery_codes"][0]})
                assert recovery.status_code == 200, recovery.text
        finally:
            await engine.dispose()

    asyncio.run(run())
