"""Pydantic schemas for notification endpoints (Master Blueprint §46-47)."""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field

from app.core.constants import NotificationType


class NotificationResponse(BaseModel):
    id: uuid.UUID
    notification_type: NotificationType
    title: str
    body: str
    link: Optional[str] = None
    read_at: Optional[datetime] = None
    created_at: datetime

    model_config = {"from_attributes": True}


class NotificationPreferencesResponse(BaseModel):
    email_enabled: bool
    in_app_enabled: bool
    push_enabled: bool = True
    quiet_start: Optional[int] = None
    quiet_end: Optional[int] = None
    timezone: Optional[str] = None
    marketing_consent: bool = False

    model_config = {"from_attributes": True}


class NotificationPreferencesUpdateRequest(BaseModel):
    email_enabled: bool
    in_app_enabled: bool
    push_enabled: bool = True
    # Left out = unchanged.
    quiet_start: Optional[int] = Field(default=None, ge=0, le=23)
    quiet_end: Optional[int] = Field(default=None, ge=0, le=23)
    timezone: Optional[str] = Field(default=None, max_length=64)
    marketing_consent: Optional[bool] = None


class PushConfigResponse(BaseModel):
    """Whether the server can send banner notifications, and the public key the browser needs to subscribe."""

    enabled: bool
    public_key: Optional[str] = None


class PushKeys(BaseModel):
    p256dh: str = Field(min_length=10, max_length=255)
    auth: str = Field(min_length=4, max_length=255)


class PushSubscribeRequest(BaseModel):
    endpoint: str = Field(min_length=10, max_length=2000)
    keys: PushKeys
    user_agent: Optional[str] = Field(default=None, max_length=300)


class PushUnsubscribeRequest(BaseModel):
    endpoint: str = Field(min_length=10, max_length=2000)
