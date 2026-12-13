"""
Banner notifications on a person's devices (Web Push, VAPID).

`NotificationService.notify()` calls `send_to_user()` right after it writes the in-app notification, so every notification the app raises
(a like, a new follower, a comment, an admin message, an upcoming trip...) also shows as a banner on the devices that turned them on, even
with the app closed. It is strictly best effort: it never raises, it has its own database session and short timeouts, and a failure is
logged and forgotten (the in-app notification is the record). Devices the push service reports as gone are removed.

Needs `pywebpush` and the VAPID keys in settings. Without them everything here is a quiet no-op.
"""
from __future__ import annotations

import asyncio
import json
import uuid
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import delete, select, update

from app.core.config import settings
from app.core.logging import get_logger
from app.db.models.push_subscription import PushSubscription
from app.db.session import AsyncSessionLocal

logger = get_logger(__name__)

MAX_FAILURES = 5          # a device that keeps failing (but is not reported gone) is dropped after this many tries in a row
SEND_TIMEOUT_S = 8        # per device
TTL_SECONDS = 60 * 60 * 24  # a banner not delivered within a day (phone off) is not worth showing late


def push_enabled() -> bool:
    return bool(settings.VAPID_PUBLIC_KEY and settings.VAPID_PRIVATE_KEY)


def _send_one(endpoint: str, p256dh: str, auth: str, payload: str) -> int:
    """Blocking send (pywebpush is synchronous): returns the HTTP status, or 0 when the library is missing. Run it in a thread."""
    try:
        from pywebpush import WebPushException, webpush
    except ImportError:  # pragma: no cover - depends on the deployment having installed it
        logger.warning("web_push_library_missing")
        return 0
    try:
        resp = webpush(
            subscription_info={"endpoint": endpoint, "keys": {"p256dh": p256dh, "auth": auth}},
            data=payload,
            vapid_private_key=settings.VAPID_PRIVATE_KEY,
            vapid_claims={"sub": settings.VAPID_SUBJECT},
            ttl=TTL_SECONDS,
            timeout=SEND_TIMEOUT_S,
        )
        return int(getattr(resp, "status_code", 201))
    except WebPushException as exc:
        status = getattr(getattr(exc, "response", None), "status_code", None)
        return int(status) if status else -1
    except Exception:  # noqa: BLE001 - network error, bad key: counted as a failure
        return -1


def library_installed() -> bool:
    try:
        import pywebpush  # noqa: F401
        return True
    except ImportError:
        return False


async def send_to_user(
    user_id: uuid.UUID, *, title: str, body: str, link: Optional[str] = None, tag: Optional[str] = None, kind: str = "notification"
) -> int:
    """Send one banner to every device of this person. Returns how many were delivered. Never raises."""
    delivered, _devices, _statuses = await _deliver(user_id, title=title, body=body, link=link, tag=tag, kind=kind)
    return delivered


async def send_test(user_id: uuid.UUID) -> dict:
    """A sample banner plus an explanation of why it did or did not arrive (server keys, library, devices, the push service's answer)."""
    info: dict = {"server_enabled": push_enabled(), "library_installed": library_installed(), "devices": 0, "delivered": 0, "statuses": []}
    if not info["server_enabled"] or not info["library_installed"]:
        return info
    delivered, devices, statuses = await _deliver(
        user_id, title="TourWayva", body="Notifications are on. You'll see likes, follows, messages and trip reminders here.", link="/app/notifications", tag="test", kind="test")
    info.update(delivered=delivered, devices=devices, statuses=statuses)
    return info


async def _deliver(
    user_id: uuid.UUID, *, title: str, body: str, link: Optional[str] = None, tag: Optional[str] = None, kind: str = "notification"
) -> tuple[int, int, list[int]]:
    """Returns (delivered, devices, the HTTP status each push service answered with: 0 = library missing, -1 = network or key error)."""
    if not push_enabled():
        return 0, 0, []
    try:
        async with AsyncSessionLocal() as db:
            subs = (await db.execute(select(PushSubscription).where(PushSubscription.user_id == user_id))).scalars().all()
            if not subs:
                return 0, 0, []
            payload = json.dumps({"title": title[:120], "body": body[:240], "url": link or "/app/notifications", "tag": tag or kind, "kind": kind})
            results = await asyncio.gather(*(asyncio.to_thread(_send_one, s.endpoint, s.p256dh, s.auth, payload) for s in subs))
            delivered = 0
            gone: list[uuid.UUID] = []
            ok: list[uuid.UUID] = []
            failed: list[uuid.UUID] = []
            for sub, status in zip(subs, results):
                if 200 <= status < 300:
                    delivered += 1
                    ok.append(sub.id)
                elif status in (404, 410):
                    gone.append(sub.id)
                elif status == 0:
                    pass  # library missing: nothing to learn about the device
                else:
                    failed.append(sub.id)
            now = datetime.now(timezone.utc)
            if ok:
                await db.execute(update(PushSubscription).where(PushSubscription.id.in_(ok)).values(failure_count=0, last_success_at=now))
            if failed:
                await db.execute(update(PushSubscription).where(PushSubscription.id.in_(failed)).values(failure_count=PushSubscription.failure_count + 1))
                await db.execute(delete(PushSubscription).where(PushSubscription.id.in_(failed), PushSubscription.failure_count >= MAX_FAILURES))
            if gone:
                await db.execute(delete(PushSubscription).where(PushSubscription.id.in_(gone)))
            await db.commit()
            return delivered, len(subs), [int(s) for s in results]
    except Exception:  # noqa: BLE001 - push must never break the request that raised the notification
        logger.warning("web_push_failed", exc_info=True)
        return 0, 0, []
