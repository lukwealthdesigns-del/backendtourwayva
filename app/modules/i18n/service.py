"""
Interface translations beyond the bundled languages.

Flow: CI/an admin pushes the English text (`set_source`). The first person to pick, say, Swahili calls GET /i18n/sw: if there is no translation yet the
server starts one (capped per day) and answers 202; the app shows English meanwhile and polls. Only new or changed English strings are translated,
in batches, every result is validated (placeholders intact) and anything the model got wrong stays English. Editors can correct any string
(`overrides`), and a correction always wins. The app caches the result by hash.
"""
from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import ProviderUnavailableError, ValidationAppError
from app.core.logging import get_logger
from app.db.models.ui_translation import UiTranslation, UiTranslationSource
from app.modules.i18n import translator as tr
from app.modules.i18n.languages import REMOTE_LANGUAGES
from app.providers.llm.openai_provider import OpenAIProvider

logger = get_logger(__name__)
STALE_GENERATION = timedelta(minutes=20)       # a "generating" row older than this is assumed dead
RETRY_AFTER_FAILURE = timedelta(minutes=30)
MIN_COVERAGE = 0.7                             # below this share of strings translated, the result is not served as "ready"
MAX_SOURCE_KEYS = 6000


def _now() -> datetime:
    return datetime.now(timezone.utc)


class I18nService:
    def __init__(self, db: AsyncSession, llm=None) -> None:
        self.db = db
        self.llm = llm or OpenAIProvider()

    # ---------------------------------------------------------------- source
    async def source(self) -> Optional[UiTranslationSource]:
        return await self.db.get(UiTranslationSource, 1)

    async def set_source(self, bundle: dict) -> str:
        flat = tr.flatten(bundle)
        if not flat or len(flat) > MAX_SOURCE_KEYS or "common.cancel" not in flat:
            raise ValidationAppError("That does not look like the English interface text (expected the app's en.json).")
        digest = tr.bundle_hash(bundle)
        row = await self.source()
        if row is None:
            self.db.add(UiTranslationSource(id=1, bundle=bundle, hash=digest))
        else:
            row.bundle, row.hash = bundle, digest
        await self.db.commit()
        return digest

    # ---------------------------------------------------------------- reading
    @staticmethod
    def served(row: UiTranslation) -> tuple[dict, str]:
        nested = tr.final_bundle(dict(row.bundle or {}), dict(row.overrides or {}))
        return nested, tr.bundle_hash(nested)

    async def get(self, language: str) -> tuple[str, Optional[dict], Optional[str]]:
        """('ready', bundle, hash) or ('pending', None, None). Starts or refreshes a translation when needed."""
        src = await self.source()
        if src is None:
            raise ProviderUnavailableError("Translations are not set up yet.")
        row = await self.db.get(UiTranslation, language)
        usable = row is not None and bool(row.bundle) and row.status != "failed"
        if row is None:
            await self.request(language)
        elif row.source_hash != src.hash and self._can_restart(row):
            await self.request(language)             # new or changed English text: translate just those strings in the background
        if usable or (row is not None and row.bundle):
            bundle, digest = self.served(row)
            return "ready", bundle, digest
        return "pending", None, None

    def _can_restart(self, row: UiTranslation) -> bool:
        if row.status == "generating":
            return bool(row.started_at and _now() - row.started_at > STALE_GENERATION)
        if row.status == "failed" or row.source_hash is None:
            return bool(not row.started_at or _now() - row.started_at > RETRY_AFTER_FAILURE)
        return True

    # ---------------------------------------------------------------- starting a job
    async def _started_today(self) -> int:
        midnight = _now().replace(hour=0, minute=0, second=0, microsecond=0)
        return (await self.db.execute(select(func.count()).select_from(UiTranslation).where(UiTranslation.started_at >= midnight))).scalar_one()

    async def request(self, language: str, *, force: bool = False, admin: bool = False) -> bool:
        """Mark the language as being generated and dispatch the job. False when the daily budget is used up (the app keeps showing English)."""
        if language not in REMOTE_LANGUAGES:
            raise ValidationAppError("That language is not available.")
        row = await self.db.get(UiTranslation, language)
        if row is not None and row.status == "generating" and not self._can_restart(row) and not force:
            return True
        new_language = row is None or not row.bundle
        if new_language and not admin and (settings.I18N_MAX_GENERATIONS_PER_DAY <= 0 or await self._started_today() >= settings.I18N_MAX_GENERATIONS_PER_DAY):
            logger.warning("i18n_daily_budget_used_up", language=language)
            return False
        if row is None:
            row = UiTranslation(language=language, bundle={}, src={}, overrides={})
            self.db.add(row)
        if force:
            row.src, row.source_hash = {}, None
        row.status, row.started_at, row.error = "generating", _now(), None
        await self.db.commit()
        await self._dispatch(language)
        return True

    async def _dispatch(self, language: str) -> None:
        if settings.tasks_execution == "background":
            try:
                from app.workers.celery_app import celery_app

                await asyncio.to_thread(celery_app.send_task, "i18n.translate", args=[language])
                return
            except Exception as exc:  # noqa: BLE001
                logger.error("i18n_enqueue_failed", error=str(exc))
        from app.db.session import AsyncSessionLocal

        async def run():
            async with AsyncSessionLocal() as session:
                await I18nService(session).generate(language)

        asyncio.create_task(run())

    # ---------------------------------------------------------------- generating
    async def generate(self, language: str) -> dict:
        src = await self.source()
        row = await self.db.get(UiTranslation, language)
        if src is None or row is None:
            return {"skipped": True}
        name = REMOTE_LANGUAGES[language]
        flat_src = tr.flatten(src.bundle)
        done = dict(row.bundle or {})
        done_src = dict(row.src or {})
        todo = tr.needs_translation(flat_src, done_src)
        failed: list[str] = []
        try:
            for batch in tr.batches(todo, settings.I18N_BATCH_KEYS):
                out = await self._translate_batch(name, language, batch)
                ok, bad = tr.accept(batch, out)
                done.update(ok)
                done_src.update({k: tr.text_hash(batch[k]) for k in ok})
                failed += bad
                row.bundle, row.src = dict(done), dict(done_src)           # progress is kept even if a later batch fails
                await self.db.commit()
        except ProviderUnavailableError as exc:
            row.status, row.error = "failed", str(exc)[:300]
            await self.db.commit()
            return {"failed": True}
        gone = [k for k in done if k not in flat_src]                       # strings removed from the app
        for k in gone:
            done.pop(k, None)
            done_src.pop(k, None)
        coverage = len([k for k in flat_src if k in done]) / max(1, len(flat_src))
        row.bundle, row.src = dict(done), dict(done_src)
        row.status = "ready" if coverage >= MIN_COVERAGE else "failed"
        row.source_hash = src.hash if not failed else None                  # incomplete: tried again later
        row.model, row.generated_at = "fast-tier", _now()
        row.error = f"{len(failed)} string(s) stayed in English" if failed else None
        await self.db.commit()
        return {"translated": len(todo) - len(failed), "failed": len(failed), "coverage": round(coverage, 3)}

    async def _translate_batch(self, name: str, code: str, batch: dict[str, str]) -> dict[str, str]:
        messages = [{"role": "system", "content": tr.system_prompt(name, code)}, {"role": "user", "content": json.dumps(batch, ensure_ascii=False)}]
        for attempt in range(2):
            resp = await self.llm.generate(messages, temperature=0.2, max_tokens=7000, tier="fast", timeout=120.0)
            try:
                return tr.parse_model_json(resp.content)
            except ValueError:
                logger.warning("i18n_batch_unparseable", language=code, attempt=attempt)
        return {}

    # ---------------------------------------------------------------- editors
    async def set_overrides(self, language: str, overrides: dict[str, str], reviewed: Optional[bool]) -> int:
        src = await self.source()
        row = await self.db.get(UiTranslation, language)
        if src is None or row is None:
            raise ValidationAppError("Nothing to correct yet for that language.")
        flat_src = tr.flatten(src.bundle)
        merged = dict(row.overrides or {})
        for k, v in overrides.items():
            if k not in flat_src:
                raise ValidationAppError(f"Unknown key: {k}")
            if v == "":
                merged.pop(k, None)                                           # an empty correction removes it
            elif not tr.valid_translation(flat_src[k], v):
                raise ValidationAppError(f"'{k}': keep every {{{{placeholder}}}} exactly as in English.")
            else:
                merged[k] = v.strip()
        row.overrides = merged
        if reviewed is not None:
            row.reviewed = reviewed
        await self.db.commit()
        return len(merged)

    async def list_status(self) -> list[dict]:
        src = await self.source()
        total = len(tr.flatten(src.bundle)) if src else 0
        rows = (await self.db.execute(select(UiTranslation).order_by(UiTranslation.language))).scalars().all()
        return [{"language": r.language, "name": REMOTE_LANGUAGES.get(r.language, r.language), "status": r.status,
                 "coverage": round(len(r.bundle or {}) / total, 3) if total else 0, "reviewed": r.reviewed, "overrides": len(r.overrides or {}),
                 "error": r.error, "generated_at": r.generated_at} for r in rows]
