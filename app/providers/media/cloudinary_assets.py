"""Server-side truth about an uploaded Moments asset (size, duration, dimensions) and removal. The SDK is blocking, so calls run in a thread."""
from __future__ import annotations

import asyncio
from typing import Optional

import cloudinary.api
import cloudinary.exceptions
import cloudinary.uploader

from app.core.exceptions import ProviderUnavailableError
from app.core.logging import get_logger
from app.providers.storage.cloudinary_provider import _ensure_configured

logger = get_logger(__name__)


async def get_asset(public_id: str, resource_type: str) -> Optional[dict]:
    """Cloudinary's own record of the asset, or None when it does not exist. Never trust sizes or durations sent by a client."""
    _ensure_configured()
    try:
        info = await asyncio.to_thread(cloudinary.api.resource, public_id, resource_type=resource_type)
    except cloudinary.exceptions.NotFound:
        return None
    except Exception as exc:  # noqa: BLE001
        logger.error("cloudinary_resource_lookup_failed", error=str(exc))
        raise ProviderUnavailableError("Could not verify the upload. Please try again.") from exc
    return {"public_id": info["public_id"], "version": info.get("version"), "bytes": info.get("bytes"), "format": info.get("format"),
            "width": info.get("width"), "height": info.get("height"), "duration": info.get("duration")}


async def delete_asset(public_id: str, resource_type: str) -> None:
    _ensure_configured()
    try:
        await asyncio.to_thread(cloudinary.uploader.destroy, public_id, resource_type=resource_type, invalidate=True)
    except Exception as exc:  # noqa: BLE001
        logger.warning("cloudinary_destroy_failed", public_id=public_id, error=str(exc))
