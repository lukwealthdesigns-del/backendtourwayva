"""Celery task: translate the interface into one language (new or changed strings only)."""
from __future__ import annotations

import asyncio
from typing import Any

from app.core.logging import get_logger
from app.db.session import AsyncSessionLocal
from app.workers.celery_app import celery_app

logger = get_logger(__name__)


@celery_app.task(name="i18n.translate", ignore_result=True, soft_time_limit=900, time_limit=1000)
def translate_language_task(language: str) -> Any:
    async def job():
        from app.modules.i18n.service import I18nService

        async with AsyncSessionLocal() as db:
            return await I18nService(db).generate(language)

    from app.workers.locks import run_exclusive          # one translation of a language at a time, however many workers run

    return asyncio.run(run_exclusive(f"i18n-{language}", 1000, job))
