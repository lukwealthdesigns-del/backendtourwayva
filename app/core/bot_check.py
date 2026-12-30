"""Cloudflare Turnstile verification for sign-up and sign-in. Does nothing until TURNSTILE_SECRET_KEY is set."""
from __future__ import annotations

from typing import Optional

import httpx
from fastapi import Depends, Header

from app.core.config import settings
from app.core.exceptions import ForbiddenError
from app.core.logging import get_logger
from app.api.dependencies import get_client_ip

logger = get_logger(__name__)

VERIFY_URL = "https://challenges.cloudflare.com/turnstile/v0/siteverify"


async def require_human(
    x_turnstile_token: Optional[str] = Header(default=None),
    client_ip: Optional[str] = Depends(get_client_ip),
) -> None:
    if not settings.TURNSTILE_SECRET_KEY:
        return
    if not x_turnstile_token or len(x_turnstile_token) > 2048:
        raise ForbiddenError("Please complete the security check and try again.")
    data = {"secret": settings.TURNSTILE_SECRET_KEY, "response": x_turnstile_token}
    if client_ip:
        data["remoteip"] = client_ip
    try:
        async with httpx.AsyncClient(timeout=8) as client:
            result = (await client.post(VERIFY_URL, data=data)).json()
    except (httpx.HTTPError, ValueError) as exc:
        # Cloudflare being unreachable must not lock everyone out; rate limits still apply.
        logger.warning("turnstile_unreachable", error=str(exc))
        return
    if not result.get("success"):
        raise ForbiddenError("The security check failed. Please try again.")
