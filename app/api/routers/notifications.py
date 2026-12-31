"""Notification endpoints (Master Blueprint §46-47)."""
from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, Request, status
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_current_user, rate_limit
from app.db.models.user import User
from app.db.session import get_db
from app.modules.notifications.schemas import (
    NotificationPreferencesResponse,
    NotificationPreferencesUpdateRequest,
    NotificationResponse,
    PushConfigResponse,
    PushSubscribeRequest,
    PushUnsubscribeRequest,
)
from app.core.config import settings
from app.modules.notifications.service import NotificationService
from app.services.web_push_service import library_installed, push_enabled, send_test, send_to_user

router = APIRouter(prefix="/notifications", tags=["Notifications"])


@router.get(
    "/stream", dependencies=[Depends(rate_limit(bucket="notifications:stream", max_requests=30, window_seconds=300, per="user"))],
)
async def notification_stream(request: Request, current_user: User = Depends(get_current_user)):
    """Live push (Server-Sent Events) for the signed-in person's open app: admin messages and broadcasts arrive at once. The
    stream ends after about ten minutes so the app reconnects with a fresh token; it is a nudge on top of GET /notifications, which
    stays the source of truth."""
    from app.services.push_service import listen

    async def frames():
        async for frame in listen(current_user.id):
            if await request.is_disconnected():
                break
            yield frame

    return StreamingResponse(frames(), media_type="text/event-stream", headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"})


@router.get("", response_model=list[NotificationResponse])
async def list_my_notifications(
    unread_only: bool = Query(default=False),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    notifications = await NotificationService(db).list_my_notifications(current_user.id, unread_only=unread_only)
    return [NotificationResponse.model_validate(n) for n in notifications]


@router.post("/read-all")
async def mark_all_notifications_read(current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    """Marks every unread notification as read. Returns `{updated: n}`."""
    return {"updated": await NotificationService(db).mark_all_read(current_user.id)}


@router.delete("", status_code=status.HTTP_200_OK)
async def clear_notifications(current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    """Deletes ALL of the caller's notifications. Returns `{deleted: n}`."""
    return {"deleted": await NotificationService(db).clear_all(current_user.id)}


@router.delete("/{notification_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_notification(
    notification_id: uuid.UUID, current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
):
    """Deletes one of the caller's notifications (404 for anyone else's or an unknown id)."""
    await NotificationService(db).delete(notification_id=notification_id, user_id=current_user.id)


@router.post("/{notification_id}/read", response_model=NotificationResponse)
async def mark_notification_read(
    notification_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    notification = await NotificationService(db).mark_read(notification_id=notification_id, user_id=current_user.id)
    return NotificationResponse.model_validate(notification)


# --- Web push (banner notifications on this device). Declared before the "/{notification_id}" routes on purpose. ---

@router.get("/push/config", response_model=PushConfigResponse)
async def push_config(current_user: User = Depends(get_current_user)):
    """Whether banner notifications are available, and the public key the browser subscribes with."""
    on = push_enabled() and library_installed()
    return PushConfigResponse(enabled=on, public_key=settings.VAPID_PUBLIC_KEY if on else None)


@router.post("/push/subscribe", status_code=status.HTTP_204_NO_CONTENT,
             dependencies=[Depends(rate_limit(bucket="notifications:push-subscribe", max_requests=20, window_seconds=300, per="user"))])
async def push_subscribe(
    payload: PushSubscribeRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    await NotificationService(db).save_push_subscription(
        user_id=current_user.id, endpoint=payload.endpoint, p256dh=payload.keys.p256dh, auth=payload.keys.auth, user_agent=payload.user_agent,
    )


@router.post("/push/unsubscribe", status_code=status.HTTP_204_NO_CONTENT)
async def push_unsubscribe(
    payload: PushUnsubscribeRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    await NotificationService(db).remove_push_subscription(user_id=current_user.id, endpoint=payload.endpoint)


@router.post("/push/test", dependencies=[Depends(rate_limit(bucket="notifications:push-test", max_requests=5, window_seconds=300, per="user"))])
async def push_test(current_user: User = Depends(get_current_user)):
    """Sends a sample banner to this person's devices so they can see it works. Returns how many devices received it."""
    return await send_test(current_user.id)   # {server_enabled, library_installed, devices, delivered, statuses}: the app turns this into a plain-language reason


@router.get("/preferences", response_model=NotificationPreferencesResponse)
async def get_preferences(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    prefs = await NotificationService(db).get_preferences(current_user.id)
    return NotificationPreferencesResponse.model_validate(prefs)


@router.put("/preferences", response_model=NotificationPreferencesResponse)
async def update_preferences(
    payload: NotificationPreferencesUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    prefs = await NotificationService(db).update_preferences(
        user_id=current_user.id, email_enabled=payload.email_enabled, in_app_enabled=payload.in_app_enabled, push_enabled=payload.push_enabled, extra={k: v for k, v in payload.model_dump(exclude_unset=True).items()
                       if k in ("quiet_start", "quiet_end", "timezone", "marketing_consent") and (v is not None or k.startswith("quiet"))},
    )
    return NotificationPreferencesResponse.model_validate(prefs)
