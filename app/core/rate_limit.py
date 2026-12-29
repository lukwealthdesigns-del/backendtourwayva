"""
Rate limiting and abuse prevention (Master Blueprint §62-63).

Fixed-window counter backed by Redis: `INCR` a key scoped to
(bucket, window) and set its expiry on first increment. Simple,
Redis-native, and correct enough for this delivery — a sliding-window
or token-bucket algorithm would smooth out edge-of-window bursts, but
fixed-window is the standard starting point and is what most rate
limiters ship with first.

Like CacheService, this never raises when Redis is unavailable. Instead of
letting everything through, it falls back to a counter held in this process:
limits then apply per server instance rather than across all of them, but
they never switch off.
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Optional

import redis.asyncio as aioredis

from app.core.config import settings
from app.core.exceptions import RateLimitedError
from app.core.logging import get_logger
from app.services.cache_service import _note_redis_failure, _redis_paused  # dev only: skip a Redis that is known to be down

logger = get_logger(__name__)

# Used only while Redis is unreachable. {key: (expires_at, {field: count})}
_local: dict[str, tuple[float, dict[str, int]]] = {}
_LOCAL_MAX_KEYS = 50_000


def _local_entry(key: str, window_seconds: int) -> dict[str, int]:
    now = time.monotonic()
    entry = _local.get(key)
    if entry is None or entry[0] <= now:
        if len(_local) >= _LOCAL_MAX_KEYS:        # bounded memory: drop expired entries, then the oldest
            for stale in [k for k, (expires, _) in _local.items() if expires <= now]:
                _local.pop(stale, None)
            while len(_local) >= _LOCAL_MAX_KEYS:
                _local.pop(next(iter(_local)))
        entry = (now + window_seconds, {})
        _local[key] = entry
    return entry[1]


def _local_peek(key: str) -> dict[str, int]:
    entry = _local.get(key)
    return entry[1] if entry and entry[0] > time.monotonic() else {}


def _local_incr(key: str, field: str, window_seconds: int) -> int:
    counts = _local_entry(key, window_seconds)
    counts[field] = counts.get(field, 0) + 1
    return counts[field]

_redis_client: Optional[aioredis.Redis] = None


def _get_client() -> aioredis.Redis:
    global _redis_client
    if _redis_client is None:
        _redis_client = aioredis.from_url(settings.REDIS_URL, decode_responses=True)
    return _redis_client


@dataclass(frozen=True)
class RateLimitResult:
    allowed: bool
    remaining: int
    retry_after_seconds: int


async def check_rate_limit(*, key: str, max_requests: int, window_seconds: int) -> RateLimitResult:
    """Increments the counter for `key` in the current fixed window
    and reports whether the caller is still within `max_requests`.
    Falls back to a per-process counter if Redis is unreachable."""
    window_id = int(time.time()) // window_seconds
    redis_key = f"ratelimit:{key}:{window_id}"

    count: Optional[int] = None
    if not _redis_paused():
        try:
            client = _get_client()
            count = await client.incr(redis_key)
            if count == 1:
                await client.expire(redis_key, window_seconds)
        except Exception as exc:  # noqa: BLE001
            _note_redis_failure("rate_limit_check_fell_back_to_local", key, exc)
            count = None
    if count is None:
        count = _local_incr(redis_key, "n", window_seconds)

    if count > max_requests:
        retry_after = window_seconds - (int(time.time()) % window_seconds)
        return RateLimitResult(allowed=False, remaining=0, retry_after_seconds=retry_after)

    return RateLimitResult(allowed=True, remaining=max_requests - count, retry_after_seconds=0)


async def enforce_rate_limit(*, key: str, max_requests: int, window_seconds: int) -> None:
    """Same as check_rate_limit but raises RateLimitedError (429)
    directly — the usual call for a FastAPI dependency."""
    result = await check_rate_limit(key=key, max_requests=max_requests, window_seconds=window_seconds)
    if not result.allowed:
        raise RateLimitedError(
            "Too many requests. Please slow down and try again shortly.",
            details={"retry_after_seconds": result.retry_after_seconds},
        )


# --- Failed-login abuse prevention (Blueprint §63: "repeated failed login") ---
#
# Two limits on one record per account. A single network gets 5 wrong guesses, so
# a stranger cannot lock the real owner out by guessing 5 times. A much higher
# account-wide cap still stops guessing that is spread across many networks.

_FAILED_LOGIN_WINDOW_SECONDS = 15 * 60
_FAILED_LOGIN_MAX_ATTEMPTS = 5            # per account and network
_FAILED_LOGIN_MAX_ACCOUNT_ATTEMPTS = 50   # per account, all networks
_TOTAL = "_total"


def _failed_login_key(email: str) -> str:
    return f"failed_logins:{email.strip().lower()}"


def _over_limit(total: int, from_network: int) -> bool:
    return total >= _FAILED_LOGIN_MAX_ACCOUNT_ATTEMPTS or from_network >= _FAILED_LOGIN_MAX_ATTEMPTS


async def record_failed_login(email: str, ip_address: Optional[str] = None) -> None:
    key, network = _failed_login_key(email), ip_address or "unknown"
    if not _redis_paused():
        try:
            client = _get_client()
            total = await client.hincrby(key, _TOTAL, 1)
            await client.hincrby(key, network, 1)
            if total == 1:
                await client.expire(key, _FAILED_LOGIN_WINDOW_SECONDS)
            return
        except Exception as exc:  # noqa: BLE001
            logger.warning("failed_login_tracking_fell_back_to_local", error=str(exc))
    _local_incr(key, _TOTAL, _FAILED_LOGIN_WINDOW_SECONDS)
    _local_incr(key, network, _FAILED_LOGIN_WINDOW_SECONDS)


async def clear_failed_logins(email: str) -> None:
    key = _failed_login_key(email)
    _local.pop(key, None)
    if _redis_paused():
        return
    try:
        await _get_client().delete(key)
    except Exception as exc:  # noqa: BLE001
        logger.warning("failed_login_clear_failed", error=str(exc))


async def is_login_locked_out(email: str, ip_address: Optional[str] = None) -> bool:
    key, network = _failed_login_key(email), ip_address or "unknown"
    local = _local_peek(key)
    if _over_limit(local.get(_TOTAL, 0), local.get(network, 0)):
        return True
    if _redis_paused():
        return False
    try:
        total, from_network = await _get_client().hmget(key, [_TOTAL, network])
        return _over_limit(int(total or 0), int(from_network or 0))
    except Exception as exc:  # noqa: BLE001
        logger.warning("failed_login_check_fell_back_to_local", error=str(exc))
        return False
