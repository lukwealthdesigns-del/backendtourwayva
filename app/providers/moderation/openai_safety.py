"""
Safety classification for Moments via OpenAI's omni-moderation model (text and images, no per-call charge).

Images are classified from their delivery URL (a photo, or a frame Cloudinary cuts from a video), each in its own request so
every frame gets its own scores. If the provider is not configured or a call fails, the caller gets ProviderUnavailableError
and must NOT publish: unchecked media waits for a retry or a human.
"""
from __future__ import annotations

import asyncio
from typing import Mapping

import httpx

from app.core.config import settings
from app.core.exceptions import ProviderUnavailableError
from app.core.logging import get_logger
from app.core.redaction import redact_secrets
from app.core.resilience import CircuitOpenError
from app.providers.http_resilience import resilient_request

logger = get_logger(__name__)
_URL = "https://api.openai.com/v1/moderations"


async def _classify(payload_item: dict) -> Mapping[str, float]:
    if settings.MOMENTS_SAFETY_PROVIDER != "openai" or not settings.OPENAI_API_KEY:
        raise ProviderUnavailableError("Safety checking is not configured.")
    headers = {"Authorization": f"Bearer {settings.OPENAI_API_KEY}", "Content-Type": "application/json"}
    body = {"model": settings.MOMENTS_SAFETY_MODEL, "input": [payload_item]}

    async def attempt() -> dict:
        async with httpx.AsyncClient(timeout=25.0) as client:
            resp = await client.post(_URL, json=body, headers=headers)
            resp.raise_for_status()
            return resp.json()

    try:
        data = await resilient_request("openai_moderation", attempt)
        return dict(data["results"][0]["category_scores"])
    except CircuitOpenError:
        raise
    except Exception as exc:  # noqa: BLE001
        logger.error("openai_moderation_failed", error=redact_secrets(exc))
        raise ProviderUnavailableError("Safety check failed.") from exc


async def classify_text(text: str) -> Mapping[str, float]:
    return await _classify({"type": "text", "text": text[:4000]})


async def classify_images(urls: list[str]) -> list[Mapping[str, float]]:
    """One score map per image URL, in order."""
    return list(await asyncio.gather(*[_classify({"type": "image_url", "image_url": {"url": u}}) for u in urls]))
