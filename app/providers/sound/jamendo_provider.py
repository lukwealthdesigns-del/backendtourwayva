"""Online sounds for Moments through Jamendo (royalty-free music; the client id stays on the server).

Only Jamendo's own audio hosts are accepted as a moment's sound, so a client cannot attach an arbitrary link. Check Jamendo's licence terms for
commercial use of its catalogue before going live with this provider.
"""
from __future__ import annotations

from typing import Optional
from urllib.parse import urlparse

import httpx

from app.core.config import settings
from app.core.exceptions import ProviderUnavailableError
from app.core.logging import get_logger
from app.core.redaction import redact_secrets
from app.providers.http_resilience import resilient_request

logger = get_logger(__name__)
_BASE = "https://api.jamendo.com/v3.0/tracks/"


def is_jamendo_audio_url(url: str) -> bool:
    try:
        p = urlparse(url)
    except ValueError:
        return False
    host = (p.hostname or "").lower()
    return p.scheme == "https" and (host == "jamendo.com" or host.endswith(".jamendo.com"))


def available() -> bool:
    return bool(settings.JAMENDO_CLIENT_ID)


def _shape(t: dict) -> Optional[dict]:
    url = t.get("audio")
    if not url or not is_jamendo_audio_url(url):
        return None
    return {"id": str(t.get("id")), "title": (t.get("name") or "")[:160], "artist": (t.get("artist_name") or "")[:120], "duration_s": float(t.get("duration") or 0),
            "url": url, "cover_url": t.get("image") or t.get("album_image") or None}


async def _get(params: dict) -> list[dict]:
    if not available():
        raise ProviderUnavailableError("Online sounds are not available right now.")
    q = {"client_id": settings.JAMENDO_CLIENT_ID, "format": "json", "audioformat": "mp32", **params}

    async def attempt() -> dict:
        async with httpx.AsyncClient(timeout=8.0) as client:
            r = await client.get(_BASE, params=q)
            r.raise_for_status()
            return r.json()

    try:
        data = await resilient_request("jamendo", attempt)
    except Exception as exc:  # noqa: BLE001
        logger.error("jamendo_failed", error=redact_secrets(exc))
        raise ProviderUnavailableError("Online sounds are not available right now.") from exc
    return [s for s in (_shape(t) for t in data.get("results", [])) if s]


async def search(query: str, *, limit: int = 24, offset: int = 0) -> list[dict]:
    return await _get({"search": query[:80], "limit": limit, "offset": offset, "order": "relevance"})


async def trending(*, limit: int = 24, offset: int = 0) -> list[dict]:
    return await _get({"limit": limit, "offset": offset, "order": "popularity_week"})
