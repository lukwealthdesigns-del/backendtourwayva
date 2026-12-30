import asyncio

import pytest

from app.core import bot_check
from app.core.config import Settings, settings
from app.core.exceptions import ForbiddenError
from app.services import api_usage_buffer as buf


def test_request_log_rows_are_written_together(monkeypatch):
    batches = []

    async def writer(rows):
        batches.append(rows)

    monkeypatch.setattr(buf, "writer", writer)
    monkeypatch.setattr(buf, "_lock", None)
    buf._pending.clear()
    full = [buf.add(path="/x", method="GET") for _ in range(buf.BATCH_SIZE)]
    assert full[-1] and not full[-2]
    assert asyncio.run(buf.flush()) == buf.BATCH_SIZE and len(batches) == 1 and not buf._pending


def test_scanning_is_required_in_production_unless_switched_off():
    base = dict(SECRET_KEY="k" * 40, DATABASE_URL="postgresql+asyncpg://a/b", SYNC_DATABASE_URL="postgresql://a/b",
                REDIS_URL="redis://x", BACKEND_CORS_ORIGINS=["https://a.example"], DEBUG=False)
    assert Settings(ENVIRONMENT="production", **base).REQUIRE_MALWARE_SCAN is True
    assert Settings(ENVIRONMENT="production", REQUIRE_MALWARE_SCAN=False, **base).REQUIRE_MALWARE_SCAN is False
    assert Settings(ENVIRONMENT="development", **base).REQUIRE_MALWARE_SCAN is False


def test_bot_check_is_off_without_a_key_and_strict_with_one(monkeypatch):
    monkeypatch.setattr(settings, "TURNSTILE_SECRET_KEY", "")
    asyncio.run(bot_check.require_human(None, None))
    monkeypatch.setattr(settings, "TURNSTILE_SECRET_KEY", "s")
    with pytest.raises(ForbiddenError):
        asyncio.run(bot_check.require_human(None, None))
