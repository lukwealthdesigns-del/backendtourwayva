"""Publishing and safety for guides. Uses the same upload ownership and safety checks as Moments."""
from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import ProviderUnavailableError
from app.core.logging import get_logger
from app.db.models.guide import Guide
from app.modules.moments import media as md
from app.modules.moments import safety_policy as sp

logger = get_logger(__name__)


def image_urls(guide: Guide, width: int = 1080) -> list[str]:
    cloud = settings.CLOUDINARY_CLOUD_NAME
    return [md.image_url(cloud, i["public_id"], width=width, version=i.get("version")) for i in guide.images or []]


async def moderate(db: AsyncSession, guide: Guide) -> str:
    """Publish only what passes. If the check cannot run, the guide stays pending and is retried."""
    from app.providers.moderation import openai_safety as safety

    thresholds = sp.Thresholds(sexual_block=settings.MOMENTS_SEXUAL_BLOCK_AT, graphic_sensitive=settings.MOMENTS_GRAPHIC_SENSITIVE_AT,
                               graphic_block=settings.MOMENTS_GRAPHIC_BLOCK_AT)
    text = "\n".join(filter(None, (guide.title, guide.place, guide.summary, guide.tips, guide.food, guide.places)))
    try:
        verdicts = [sp.judge_scores(await safety.classify_text(text[:8000]), thresholds)]
        if guide.images:
            verdicts += [sp.judge_scores(s, thresholds) for s in await safety.classify_images(image_urls(guide, 768))]
    except ProviderUnavailableError as exc:
        logger.warning("guide_moderation_unavailable", guide_id=str(guide.id), error=str(exc))
        return guide.status
    status, sensitivity = sp.post_state(sp.combine(verdicts))
    # Guides have no blur screen, so anything sensitive waits for a person.
    guide.status = "held" if status == "published" and sensitivity not in (None, "none") else status
    await db.commit()
    return guide.status


async def sweep_pending(db: AsyncSession, limit: int = 50) -> int:
    rows = (await db.execute(select(Guide).where(Guide.status == "pending").order_by(Guide.created_at).limit(limit))).scalars().all()
    published = 0
    for guide_id in [g.id for g in rows]:
        guide = await db.get(Guide, guide_id)
        published += await moderate(db, guide) == "published"
    return published
