"""GIF search for comments through GIPHY (the API key stays on the server; results are filtered to PG-13 and below)."""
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
_BASE = "https://api.giphy.com/v1/gifs"


def is_giphy_url(url: str) -> bool:
    """Only GIPHY's own media hosts are accepted as a comment's GIF, so a client cannot attach an arbitrary link."""
    try:
        p = urlparse(url)
    except ValueError:
        return False
    host = (p.hostname or "").lower()
    return p.scheme == "https" and (host == "giphy.com" or host.endswith(".giphy.com"))


def _shape(item: dict) -> Optional[dict]:
    img = (item.get("images") or {})
    full = (img.get("fixed_height") or img.get("original") or {}).get("url")
    still = (img.get("fixed_height_still") or {}).get("url")
    if not full or not is_giphy_url(full):
        return None
    return {"id": item.get("id"), "title": (item.get("title") or "")[:120], "url": full, "preview_url": still or full,
            "width": int((img.get("fixed_height") or {}).get("width") or 0), "height": int((img.get("fixed_height") or {}).get("height") or 0)}


async def _get(path: str, params: dict) -> list[dict]:
    if not settings.GIPHY_API_KEY:
        raise ProviderUnavailableError("GIF search is not available right now.")
    q = {"api_key": settings.GIPHY_API_KEY, "rating": "pg-13", **params}

    async def attempt() -> dict:
        async with httpx.AsyncClient(timeout=8.0) as client:
            r = await client.get(f"{_BASE}/{path}", params=q)
            r.raise_for_status()
            return r.json()

    try:
        data = await resilient_request("giphy", attempt)
    except Exception as exc:  # noqa: BLE001
        logger.error("giphy_failed", error=redact_secrets(exc))
        raise ProviderUnavailableError("GIF search is not available right now.") from exc
    return [s for s in (_shape(i) for i in data.get("data", [])) if s]


async def search(query: str, *, limit: int = 24, offset: int = 0, lang: str = "en") -> list[dict]:
    return await _get("search", {"q": query[:80], "limit": limit, "offset": offset, "lang": lang})


async def trending(*, limit: int = 24, offset: int = 0) -> list[dict]:
    return await _get("trending", {"limit": limit, "offset": offset})
