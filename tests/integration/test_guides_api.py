"""Post, check, read, like, report and moderate a guide (RUN_DB_TESTS=1)."""
import asyncio
import hashlib
import os
import uuid

import pytest

pytestmark = pytest.mark.skipif(not os.getenv("RUN_DB_TESTS"), reason="needs a migrated test database")


def test_guide_life(monkeypatch):
    import httpx

    from app.api.dependencies import get_current_user, get_current_user_or_guest
    from app.core.config import settings
    from app.core.constants import UserStatus
    from app.core.security import create_access_token
    from app.db.models.user import User
    from app.db.session import AsyncSessionLocal, engine
    from app.main import app
    from app.modules.guides import service
    from app.providers.moderation import openai_safety

    async def clean(*args):
        return [{}] * len(args[0]) if isinstance(args[0], list) else {}

    monkeypatch.setattr(openai_safety, "classify_text", clean)
    monkeypatch.setattr(openai_safety, "classify_images", clean)
    monkeypatch.setattr(settings, "CLOUDINARY_CLOUD_NAME", "demo")
    monkeypatch.setattr(settings, "CLOUDINARY_API_SECRET", "s3cret")

    def person(name):
        tag = uuid.uuid4().hex[:10]
        return User(first_name=name, last_name="T", username=f"{name.lower()}{tag}"[:20], email=f"{tag}@example.com",
                    status=UserStatus.ACTIVE, is_active=True, wayva_id=f"W{tag}")

    async def run():
        async with AsyncSessionLocal() as db:
            people = [person(n) for n in ("Author", "One", "Two", "Three")]
            db.add_all(people)
            await db.commit()
        author, one, two, three = people
        acting = {"user": author}
        for dependency in (get_current_user, get_current_user_or_guest):
            app.dependency_overrides[dependency] = lambda: acting["user"]
        try:
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                def as_(user):
                    acting["user"] = user
                    client.headers["Authorization"] = f"Bearer {create_access_token(str(user.id))}"

                as_(author)
                public_id = f"{settings.CLOUDINARY_MOMENTS_FOLDER.strip('/')}/{author.id}/abc"
                signature = hashlib.sha1(f"public_id={public_id}&version=1s3cret".encode()).hexdigest()
                place = f"Calabar{uuid.uuid4().hex[:6]}"
                body = {"title": "A weekend well spent", "place": place, "category": "food",
                        "summary": "Where to eat and what to see in two easy days.", "food": "Try the local soup.",
                        "images": [{"public_id": public_id, "version": 1, "signature": signature}]}
                forged = await client.post("/api/v1/guides", json={**body, "images": [{"public_id": public_id, "version": 1, "signature": "bad"}]})
                assert forged.status_code in (400, 422), forged.text
                made = await client.post("/api/v1/guides", json=body)
                assert made.status_code == 201 and made.json()["status"] == "published", made.text
                path = f"/api/v1/guides/{made.json()['id']}"

                as_(one)
                listed = (await client.get("/api/v1/guides", params={"q": place})).json()["items"]
                assert [g["title"] for g in listed] == ["A weekend well spent"] and listed[0]["images"][0].startswith("https://res.cloudinary.com/demo/")
                assert (await client.get(path)).json()["views"] == 1
                assert (await client.get(path)).json()["views"] == 1                      # one view per person
                assert (await client.post(f"{path}/like")).json() == {"liked": True, "likes": 1}
                assert (await client.post(f"{path}/like")).json()["likes"] == 1
                assert (await client.delete(f"{path}/like")).json()["likes"] == 0
                assert (await client.delete(path)).status_code == 403
                for reporter in (one, two, three):
                    as_(reporter)
                    assert (await client.post(f"{path}/report", json={"reason": "misleading"})).status_code == 204
                as_(one)
                assert (await client.get(path)).status_code == 404                        # held after three reports
                as_(author)
                assert (await client.get(path)).json()["status"] == "held"
                assert (await client.delete(path)).status_code == 204
        finally:
            app.dependency_overrides.clear()
            await engine.dispose()

    asyncio.run(run())
