"""Browse places at a destination by category."""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, Query

from app.api.dependencies import get_current_user, rate_limit
from app.core.exceptions import ValidationAppError
from app.db.models.user import User
from app.modules.places.explore import CATEGORIES, explore

router = APIRouter(prefix="/explore", tags=["explore"])


@router.get("", dependencies=[Depends(rate_limit(bucket="explore", max_requests=60, window_seconds=3600, per="user"))])
async def explore_places(
    destination: str = Query(..., min_length=2, max_length=200),
    category: str = Query(..., max_length=30),
    language: Optional[str] = Query(default=None, pattern=r"^[a-z]{2}$"),
    current_user: User = Depends(get_current_user),
):
    if category not in CATEGORIES:
        raise ValidationAppError("Unknown category.")
    return {"results": await explore(destination.strip(), category, language=language)}
