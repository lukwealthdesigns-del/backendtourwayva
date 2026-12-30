"""
Inbound request log, written in batches.

Every request is still counted (admin analytics depend on that), but instead of
one database transaction per request the rows are written together: when
BATCH_SIZE have collected, every FLUSH_SECONDS, and on shutdown. If the process
is killed, at most one unwritten batch of statistics is lost.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable, Optional

from app.core.logging import get_logger

logger = get_logger(__name__)

BATCH_SIZE = 100
FLUSH_SECONDS = 10.0
MAX_PENDING = 5_000          # if the database is down, the oldest rows are dropped rather than filling memory

_pending: list[dict[str, Any]] = []
_lock: Optional[asyncio.Lock] = None


async def _write(rows: list[dict[str, Any]]) -> None:
    from sqlalchemy import insert

    from app.db.models.analytics import ApiUsageRecord
    from app.db.session import AsyncSessionLocal

    async with AsyncSessionLocal() as db:
        await db.execute(insert(ApiUsageRecord), rows)
        await db.commit()


writer: Callable[[list[dict[str, Any]]], Awaitable[None]] = _write


def add(**row: Any) -> bool:
    """Queue one row. True when a full batch is waiting."""
    row.setdefault("created_at", datetime.now(timezone.utc))
    _pending.append(row)
    if len(_pending) > MAX_PENDING:
        del _pending[: len(_pending) - MAX_PENDING]
    return len(_pending) >= BATCH_SIZE


async def flush() -> int:
    global _lock
    if _lock is None:
        _lock = asyncio.Lock()
    async with _lock:
        rows, _pending[:] = list(_pending), []
        if not rows:
            return 0
        try:
            await writer(rows)
        except Exception as exc:  # noqa: BLE001 - statistics must never affect requests
            logger.warning("api_usage_record_failed", error=str(exc), dropped=len(rows))
            return 0
        return len(rows)


async def run_periodically() -> None:
    while True:
        await asyncio.sleep(FLUSH_SECONDS)
        await flush()
