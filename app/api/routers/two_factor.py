"""Set up, switch on and switch off two-factor sign-in for the signed-in account."""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, Header
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_client_ip, get_current_user, rate_limit
from app.core.exceptions import ValidationAppError
from app.db.models.user import User
from app.db.session import get_db
from app.modules.auth import mfa
from app.modules.auth.service import AuthService

router = APIRouter(prefix="/auth/2fa", tags=["auth"])
_limit = Depends(rate_limit(bucket="auth:2fa", max_requests=10, window_seconds=600, per="user"))


class CodeRequest(BaseModel):
    code: str = Field(..., min_length=6, max_length=20)


class StatusResponse(BaseModel):
    enabled: bool
    recovery_codes_left: int


class SetupResponse(BaseModel):
    secret: str
    otpauth_url: str


class EnableResponse(BaseModel):
    recovery_codes: list[str]
    access_token: str
    refresh_token: str


@router.get("", response_model=StatusResponse)
async def status(current_user: User = Depends(get_current_user)):
    return StatusResponse(enabled=mfa.is_enabled(current_user), recovery_codes_left=len(current_user.totp_recovery_codes or []))


@router.post("/setup", response_model=SetupResponse, dependencies=[_limit])
async def setup(current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    if mfa.is_enabled(current_user):
        raise ValidationAppError("Two-factor sign-in is already on.")
    secret = mfa.new_secret()
    current_user.totp_secret = mfa.encrypt(secret)
    await db.commit()
    return SetupResponse(secret=secret, otpauth_url=mfa.otpauth_url(secret, current_user.email))


@router.post("/enable", response_model=EnableResponse, dependencies=[_limit])
async def enable(
    payload: CodeRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    client_ip: Optional[str] = Depends(get_client_ip),
    user_agent: Optional[str] = Header(default=None),
):
    """Proves the app is set up, then signs out every other session."""
    if mfa.is_enabled(current_user) or not current_user.totp_secret or not mfa.verify(current_user, payload.code):
        raise ValidationAppError("That code is not right. Check your authenticator app and try again.")
    codes = mfa.enable(current_user)
    service = AuthService(db)
    await service._revoke_all_sessions(current_user, reason="two_factor_enabled")
    await db.commit()
    access, refresh = await service.start_session(current_user, ip_address=client_ip, user_agent=user_agent)
    return EnableResponse(recovery_codes=codes, access_token=access, refresh_token=refresh)


@router.post("/disable", response_model=StatusResponse, dependencies=[_limit])
async def disable(payload: CodeRequest, current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    if not mfa.is_enabled(current_user) or not mfa.verify(current_user, payload.code):
        raise ValidationAppError("That code is not right.")
    mfa.disable(current_user)
    await db.commit()
    return StatusResponse(enabled=False, recovery_codes_left=0)
