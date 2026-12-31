"""Quiet hours: banners wait; the notification itself is still recorded in the app."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional
from zoneinfo import ZoneInfo


def is_quiet(start: Optional[int], end: Optional[int], tz: Optional[str], now: Optional[datetime] = None) -> bool:
    if start is None or end is None or start == end:
        return False
    try:
        zone = ZoneInfo(tz or "UTC")
    except Exception:  # noqa: BLE001 - an unknown zone must not silence or break anything
        zone = timezone.utc
    hour = (now or datetime.now(timezone.utc)).astimezone(zone).hour
    return start <= hour < end if start < end else hour >= start or hour < end
