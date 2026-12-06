"""Celery tasks for Moments: the safety check on a new post, and a sweeper that retries any check that could not run."""
from __future__ import annotations

import asyncio
import uuid
from typing import Any

from app.core.exceptions import ProviderUnavailableError
from app.core.logging import get_logger
from app.db.session import AsyncSessionLocal
from app.workers.celery_app import celery_app

logger = get_logger(__name__)


@celery_app.task(name="moments.moderate", bind=True, max_retries=6, ignore_result=True)
def moderate_moment_task(self, moment_id: str) -> Any:
    """Safety-check one pending moment. If the checker is unavailable the post stays pending and the task retries with backoff
    (30s, 60s, 2m ... ); it is never published unchecked."""
    async def job():
        from app.modules.moments.service import MomentsService

        async with AsyncSessionLocal() as db:
            return await MomentsService(db).moderate(uuid.UUID(moment_id))

    try:
        asyncio.run(job())
    except ProviderUnavailableError as exc:
        raise self.retry(exc=exc, countdown=min(1800, 30 * (2 ** self.request.retries)))


@celery_app.task(name="moments.sweep_pending", ignore_result=True)
def sweep_pending_task() -> Any:
    """Re-queue posts that have been pending for more than two minutes (a lost message, or a long outage of the safety provider)."""
    async def job():
        from app.modules.moments.service import MomentsService

        async with AsyncSessionLocal() as db:
            ids = await MomentsService(db).pending_ids(older_than_s=120, limit=100)
        for i in ids:
            celery_app.send_task("moments.moderate", args=[str(i)])
        return len(ids)

    from app.workers.locks import run_exclusive        # one sweeper at a time, however many beat/worker replicas run

    return asyncio.run(run_exclusive("moments-sweep", 90, job))
