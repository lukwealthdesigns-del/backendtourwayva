"""Rate limits and lockout without Redis, and the size limit for undeclared bodies."""
import asyncio

import pytest

from app.core import rate_limit as rl
from app.core.body_limit import UndeclaredBodyLimit


@pytest.fixture(autouse=True)
def redis_down(monkeypatch):
    def broken():
        raise ConnectionError("redis is down")

    monkeypatch.setattr(rl, "_get_client", broken)
    monkeypatch.setattr(rl, "_redis_paused", lambda: False)
    monkeypatch.setattr(rl, "_note_redis_failure", lambda *a: None)
    rl._local.clear()


def test_rate_limit_still_applies_without_redis():
    async def run():
        return [(await rl.check_rate_limit(key="k", max_requests=3, window_seconds=3600)).allowed for _ in range(4)]

    assert asyncio.run(run()) == [True, True, True, False]


def test_five_wrong_guesses_lock_only_that_network():
    async def run():
        for _ in range(5):
            await rl.record_failed_login("a@b.com", "1.1.1.1")
        attacker = await rl.is_login_locked_out("a@b.com", "1.1.1.1")
        owner = await rl.is_login_locked_out("a@b.com", "2.2.2.2")
        await rl.clear_failed_logins("a@b.com")
        return attacker, owner, await rl.is_login_locked_out("a@b.com", "1.1.1.1")

    assert asyncio.run(run()) == (True, False, False)


def test_guessing_spread_over_many_networks_is_still_capped():
    async def run():
        for i in range(50):
            await rl.record_failed_login("a@b.com", f"10.0.0.{i}")
        return await rl.is_login_locked_out("a@b.com", "2.2.2.2")

    assert asyncio.run(run()) is True


def _post(chunks, limit):
    received, sent = [], []

    async def app(scope, receive, send):
        while True:
            message = await receive()
            received.append(message["body"])
            if not message.get("more_body"):
                break

    queue = [{"type": "http.request", "body": c, "more_body": i < len(chunks) - 1} for i, c in enumerate(chunks)]

    async def receive():
        return queue.pop(0)

    async def send(message):
        sent.append(message)

    scope = {"type": "http", "method": "POST", "headers": []}
    asyncio.run(UndeclaredBodyLimit(app, max_bytes=lambda: limit)(scope, receive, send))
    return b"".join(received), sent


def test_undeclared_body_within_the_limit_passes_unchanged():
    assert _post([b"abc", b"def"], 10) == (b"abcdef", [])


def test_undeclared_body_over_the_limit_is_rejected():
    body, sent = _post([b"abcdef", b"ghijkl"], 10)
    assert body == b"" and sent[0]["status"] == 413
