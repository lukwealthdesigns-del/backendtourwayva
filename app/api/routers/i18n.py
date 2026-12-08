"""
Interface translations for languages that are not bundled with the app.

Public (no sign-in: the language picker runs before an account exists): GET /i18n/{language} returns the bundle (200, with an ETag the app caches by),
or 202 while it is still being translated (the app shows English meanwhile and polls), 404 for a language that is not on the allowlist.
Admin (`content:manage`): push the English text, see progress, regenerate a language, correct strings. Every admin action is audit-logged.
"""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_client_ip, get_current_user, rate_limit, require_admin_permission
from app.core.constants import AuditResult
from app.core.exceptions import NotFoundError
from app.db.models.user import User
from app.db.session import get_db
from app.modules.i18n.languages import REMOTE_LANGUAGES
from app.modules.i18n.service import I18nService

router = APIRouter(prefix="/i18n", tags=["i18n"])
admin_router = APIRouter(prefix="/admin/i18n", tags=["Admin: Translations"], dependencies=[Depends(require_admin_permission("content:manage"))])


def _etag(digest: str) -> str:
    return f'"{digest}"'


@router.get("/{language}", dependencies=[Depends(rate_limit(bucket="i18n:get", max_requests=120, window_seconds=600, per="ip"))])
async def get_ui_translation(language: str, request: Request, db: AsyncSession = Depends(get_db)):
    if language not in REMOTE_LANGUAGES:
        raise NotFoundError("That language is not available as a download.")
    state, bundle, digest = await I18nService(db).get(language)
    if state == "pending":
        return JSONResponse({"status": "pending", "language": language}, status_code=202, headers={"Retry-After": "6", "Cache-Control": "no-store"})
    sent = (request.headers.get("if-none-match") or "").replace("W/", "").strip('" ')
    headers = {"ETag": _etag(digest), "Cache-Control": "public, max-age=300"}
    if sent == digest:
        return Response(status_code=304, headers=headers)
    return JSONResponse({"language": language, "hash": digest, "bundle": bundle, "machine_translated": True}, headers=headers)


# ------------------------------------------------------------------ admin
class SourceRequest(BaseModel):
    bundle: dict


class OverridesRequest(BaseModel):
    overrides: dict[str, str] = Field(default_factory=dict, max_length=500)
    reviewed: Optional[bool] = None


@admin_router.put("/source", dependencies=[Depends(rate_limit(bucket="admin:i18n:source", max_requests=30, window_seconds=3600, per="user"))])
async def push_source(payload: SourceRequest, current_user: User = Depends(get_current_user), client_ip: Optional[str] = Depends(get_client_ip), db: AsyncSession = Depends(get_db)):
    """The English text of the app (its en.json). Languages are re-translated incrementally: only new or changed strings."""
    from app.modules.admin.admin_service import AdminService

    digest = await I18nService(db).set_source(payload.bundle)
    await AdminService(db).log(admin_user_id=current_user.id, action="i18n.source_updated", target_type="i18n", target_id="source", result=AuditResult.SUCCESS, metadata={"hash": digest}, ip_address=client_ip)
    return {"hash": digest}


@admin_router.get("")
async def list_translations(current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    return {"languages": await I18nService(db).list_status()}


@admin_router.post("/{language}/regenerate", status_code=202, dependencies=[Depends(rate_limit(bucket="admin:i18n:regen", max_requests=30, window_seconds=3600, per="user"))])
async def regenerate(language: str, current_user: User = Depends(get_current_user), client_ip: Optional[str] = Depends(get_client_ip), db: AsyncSession = Depends(get_db)):
    from app.modules.admin.admin_service import AdminService

    await I18nService(db).request(language, force=True, admin=True)
    await AdminService(db).log(admin_user_id=current_user.id, action="i18n.regenerated", target_type="i18n", target_id=language, result=AuditResult.SUCCESS, ip_address=client_ip)
    return {"status": "generating", "language": language}


@admin_router.put("/{language}/overrides", dependencies=[Depends(rate_limit(bucket="admin:i18n:overrides", max_requests=120, window_seconds=3600, per="user"))])
async def set_overrides(language: str, payload: OverridesRequest, current_user: User = Depends(get_current_user), client_ip: Optional[str] = Depends(get_client_ip), db: AsyncSession = Depends(get_db)):
    from app.modules.admin.admin_service import AdminService

    count = await I18nService(db).set_overrides(language, payload.overrides, payload.reviewed)
    await AdminService(db).log(admin_user_id=current_user.id, action="i18n.corrected", target_type="i18n", target_id=language, result=AuditResult.SUCCESS,
                               metadata={"changed": len(payload.overrides), "total_overrides": count}, ip_address=client_ip)
    return {"overrides": count}
