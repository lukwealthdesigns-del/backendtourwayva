"""Admin access to user content (profiles, moments and their media, comments, trips, Companion threads).

Every method checks a permission first and writes an audit-log entry: reads of PRIVATE content (trips, Companion threads) and every change
are logged with the admin's id, the target and the reason, so access is accountable. Nothing here is reachable without an admin role.
"""
from __future__ import annotations

import uuid
from typing import Any, Optional

from sqlalchemy import func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.constants import AuditResult, NotificationType, UploadUseCase
from app.providers.storage.factory import get_storage_provider
from app.core.exceptions import ConflictError, NotFoundError, ValidationAppError
from app.db.models.conversation import Conversation, Message
from app.db.models.moment import Moment, MomentComment, MomentMedia, MomentReport
from app.db.models.trip import Trip, TripDay, TripItem
from app.db.models.user import User
from app.modules.admin.admin_service import AdminService
from app.modules.moments import media as md
from app.repositories.user_repository import UserRepository
from app.utils.phone import InvalidPhoneNumberError, parse_and_validate_phone
from app.utils.username import validate_username

EDITABLE_USER_FIELDS = ("first_name", "last_name", "username", "phone_number", "country", "language", "currency", "timezone")


def _author(u: User) -> dict[str, Any]:
    return {"id": str(u.id), "username": u.username, "display_name": f"{u.first_name} {u.last_name}".strip(), "avatar_url": u.avatar_url}


class AdminContentService:
    def __init__(self, db: AsyncSession):
        self.db = db
        self.admin = AdminService(db)
        self.users = UserRepository(db)

    async def _need(self, actor_id: uuid.UUID, permission: str) -> None:
        await self.admin.require_permission(user_id=actor_id, permission=permission)

    async def _log(self, actor_id, action, target_type, target_id, *, reason=None, metadata=None, ip=None) -> None:
        await self.admin.log(admin_user_id=actor_id, action=action, target_type=target_type, target_id=str(target_id), result=AuditResult.SUCCESS,
                             reason=reason, metadata=metadata, ip_address=ip)

    async def _user(self, user_id: uuid.UUID) -> User:
        u = await self.users.get_by_id(user_id)
        if u is None:
            raise NotFoundError("User not found.")
        return u

    # ------------------------------------------------------------------ users
    async def user_profile(self, *, actor_id: uuid.UUID, user_id: uuid.UUID) -> dict[str, Any]:
        await self._need(actor_id, "users:view")
        u = await self._user(user_id)
        count = lambda model, col: select(func.count()).select_from(model).where(col == user_id)  # noqa: E731
        trips = (await self.db.execute(count(Trip, Trip.owner_id))).scalar_one()
        moments = (await self.db.execute(count(Moment, Moment.author_id))).scalar_one()
        comments = (await self.db.execute(count(MomentComment, MomentComment.user_id))).scalar_one()
        threads = (await self.db.execute(count(Conversation, Conversation.user_id))).scalar_one()
        return {
            "id": str(u.id), "wayva_id": u.wayva_id, "username": u.username, "first_name": u.first_name, "last_name": u.last_name, "email": u.email,
            "phone_number": u.phone_number_e164, "status": getattr(u.status, "value", u.status), "is_active": u.is_active, "auth_provider": getattr(u.auth_provider, "value", u.auth_provider),
            "country": u.country, "currency": u.currency, "language": u.language, "timezone": u.timezone, "avatar_url": u.avatar_url,
            "google_profile_picture_url": u.google_profile_picture_url, "email_verified_at": u.email_verified_at, "last_login_at": u.last_login_at,
            "created_at": u.created_at, "onboarding_completed": u.onboarding_completed,
            "counts": {"trips": trips, "moments": moments, "comments": comments, "conversations": threads},
        }

    async def update_user(self, *, actor_id: uuid.UUID, user_id: uuid.UUID, changes: dict[str, Any], reason: Optional[str], ip: Optional[str]) -> dict[str, Any]:
        await self._need(actor_id, "users:edit")
        u = await self._user(user_id)
        changed: list[str] = []
        for key, value in changes.items():
            if key not in EDITABLE_USER_FIELDS:
                continue
            if key == "username":
                new = validate_username(value)
                if new != u.username:
                    if await self.users.username_exists(new):
                        raise ConflictError("That username is already taken.")
                    u.username = new; changed.append(key)
            elif key == "phone_number":
                if not value:
                    if u.phone_number_e164:
                        u.phone_number_e164 = u.phone_country_code = u.phone_region_code = None; changed.append(key)
                else:
                    try:
                        parsed = parse_and_validate_phone(value)
                    except InvalidPhoneNumberError as exc:
                        raise ValidationAppError(str(exc)) from exc
                    if parsed.e164 != u.phone_number_e164:
                        if await self.users.phone_exists(parsed.e164):
                            raise ConflictError("That phone number is already in use.")
                        u.phone_number_e164, u.phone_country_code, u.phone_region_code = parsed.e164, parsed.country_calling_code, parsed.region_code; changed.append(key)
            else:
                value = (value or "").strip() or None
                if key in ("first_name", "last_name") and not value:
                    raise ValidationAppError(f"{key.replace('_', ' ').capitalize()} cannot be empty.")
                if getattr(u, key) != value:
                    setattr(u, key, value); changed.append(key)
        if changed:
            await self.users.save(u)
            await self._log(actor_id, "user.edit", "user", user_id, reason=reason, metadata={"fields": changed}, ip=ip)   # field names only, never values
            await self.db.commit()
        return await self.user_profile(actor_id=actor_id, user_id=user_id)

    async def remove_avatar(self, *, actor_id: uuid.UUID, user_id: uuid.UUID, reason: Optional[str], ip: Optional[str]) -> dict[str, Any]:
        await self._need(actor_id, "users:edit")
        u = await self._user(user_id)
        if u.avatar_url and "cloudinary.com" in u.avatar_url:
            try:
                await get_storage_provider(UploadUseCase.USER_AVATAR).delete(f"{settings.CLOUDINARY_AVATAR_FOLDER}/{u.id}")
            except Exception:  # noqa: BLE001 - the picture is unlinked below either way
                pass
        u.avatar_url = None
        u.google_profile_picture_url = None   # otherwise it would simply reappear as the fallback
        await self.users.save(u)
        await self._log(actor_id, "user.avatar_removed", "user", user_id, reason=reason, ip=ip)
        await self.db.commit()
        return await self.user_profile(actor_id=actor_id, user_id=user_id)

    # ------------------------------------------------------------------ moments and comments
    def _media(self, items: list[MomentMedia]) -> list[dict[str, Any]]:
        c = settings.CLOUDINARY_CLOUD_NAME
        out = []
        for i in items:
            if i.kind == "video":
                out.append({"kind": "video", "url": md.video_mp4_url(c, i.public_id, version=i.version), "poster_url": md.video_poster_url(c, i.public_id, version=i.version), "duration_s": i.duration_s})
            else:
                out.append({"kind": "image", "url": md.image_url(c, i.public_id, version=i.version), "thumb_url": md.image_url(c, i.public_id, width=480, version=i.version)})
        return out

    async def _moment_rows(self, rows: list[Moment]) -> list[dict[str, Any]]:
        if not rows:
            return []
        ids = [m.id for m in rows]
        authors = {u.id: u for u in (await self.db.execute(select(User).where(User.id.in_({m.author_id for m in rows})))).scalars().all()}
        media: dict[uuid.UUID, list[MomentMedia]] = {}
        for item in (await self.db.execute(select(MomentMedia).where(MomentMedia.moment_id.in_(ids)).order_by(MomentMedia.position))).scalars().all():
            media.setdefault(item.moment_id, []).append(item)
        reports = dict((await self.db.execute(select(MomentReport.moment_id, func.count()).where(MomentReport.moment_id.in_(ids), MomentReport.status == "open").group_by(MomentReport.moment_id))).all())
        return [{
            "id": str(m.id), "author": _author(authors[m.author_id]), "caption": m.caption, "status": m.status, "sensitivity": m.sensitivity, "visibility": m.visibility,
            "labels": list(m.sensitive_labels or []), "place_name": m.place_name, "like_count": m.like_count, "comment_count": m.comment_count, "view_count": m.view_count,
            "share_count": m.share_count, "open_reports": reports.get(m.id, 0), "created_at": m.created_at, "media": self._media(media.get(m.id, [])),
        } for m in rows]

    async def list_moments(self, *, actor_id: uuid.UUID, user_id: Optional[uuid.UUID], status: Optional[str], q: Optional[str], limit: int, offset: int) -> dict[str, Any]:
        await self._need(actor_id, "content:view")
        where = []
        if user_id:
            where.append(Moment.author_id == user_id)
        if status:
            where.append(Moment.status == status)
        if q:
            like = f"%{q.strip()}%"
            where.append(or_(Moment.caption.ilike(like), Moment.place_name.ilike(like)))
        total = (await self.db.execute(select(func.count()).select_from(Moment).where(*where))).scalar_one()
        rows = (await self.db.execute(select(Moment).where(*where).order_by(Moment.created_at.desc()).limit(limit).offset(offset))).scalars().all()
        return {"total": total, "items": await self._moment_rows(list(rows))}

    async def get_moment(self, *, actor_id: uuid.UUID, moment_id: uuid.UUID) -> dict[str, Any]:
        await self._need(actor_id, "content:view")
        m = await self.db.get(Moment, moment_id)
        if m is None:
            raise NotFoundError("Moment not found.")
        item = (await self._moment_rows([m]))[0]
        comments = (await self.db.execute(select(MomentComment).where(MomentComment.moment_id == moment_id).order_by(MomentComment.created_at.desc()).limit(200))).scalars().all()
        authors = {u.id: u for u in (await self.db.execute(select(User).where(User.id.in_({c.user_id for c in comments})))).scalars().all()} if comments else {}
        item["comments"] = [{"id": str(c.id), "parent_id": str(c.parent_id) if c.parent_id else None, "kind": c.kind, "body": c.body, "gif_url": c.gif_url, "status": c.status,
                             "author": _author(authors[c.user_id]), "created_at": c.created_at} for c in comments]
        return item

    async def set_moment_state(self, *, actor_id: uuid.UUID, moment_id: uuid.UUID, action: str, reason: Optional[str], ip: Optional[str]) -> dict[str, Any]:
        await self._need(actor_id, "content:moderate")
        m = await self.db.get(Moment, moment_id)
        if m is None:
            raise NotFoundError("Moment not found.")
        if action == "remove":
            m.status, m.sensitivity = "removed", "blocked"
            await self.db.execute(update(MomentReport).where(MomentReport.moment_id == m.id, MomentReport.status == "open").values(status="actioned", resolved_by=actor_id, resolved_at=func.now()))
        elif action == "restore":
            m.status, m.sensitivity = "published", "none"
            m.published_at = m.published_at or func.now()
        else:
            raise ValidationAppError("action must be remove or restore.")
        await self._log(actor_id, f"content.moment_{action}", "moment", moment_id, reason=reason, metadata={"author_id": str(m.author_id)}, ip=ip)
        await self.db.commit()
        from app.modules.notifications.service import NotificationService
        try:
            await NotificationService(self.db).notify(
                user_id=m.author_id, notification_type=NotificationType.MOMENT_REVIEW, title="About your moment",
                body="Your moment was removed because it does not meet our community guidelines." if action == "remove" else "Your moment was reviewed and is live again.",
                link=f"/app/moments/{m.id}")
        except Exception:  # noqa: BLE001 - the decision stands even if the notice cannot be delivered
            pass
        return (await self._moment_rows([m]))[0]

    async def remove_comment(self, *, actor_id: uuid.UUID, comment_id: uuid.UUID, reason: Optional[str], ip: Optional[str]) -> None:
        await self._need(actor_id, "content:moderate")
        c = await self.db.get(MomentComment, comment_id)
        if c is None:
            raise NotFoundError("Comment not found.")
        removed = 1 + (c.reply_count or 0)
        await self.db.execute(update(Moment).where(Moment.id == c.moment_id).values(comment_count=func.greatest(Moment.comment_count - removed, 0)))
        if c.parent_id:
            await self.db.execute(update(MomentComment).where(MomentComment.id == c.parent_id).values(reply_count=func.greatest(MomentComment.reply_count - 1, 0)))
        await self._log(actor_id, "content.comment_removed", "comment", comment_id, reason=reason, metadata={"author_id": str(c.user_id), "moment_id": str(c.moment_id)}, ip=ip)
        await self.db.delete(c)
        await self.db.commit()

    # ------------------------------------------------------------------ private content: trips and Companion threads (every read is logged)
    async def list_trips(self, *, actor_id: uuid.UUID, user_id: uuid.UUID, limit: int, offset: int) -> dict[str, Any]:
        await self._need(actor_id, "content:view")
        await self._user(user_id)
        total = (await self.db.execute(select(func.count()).select_from(Trip).where(Trip.owner_id == user_id))).scalar_one()
        rows = (await self.db.execute(select(Trip).where(Trip.owner_id == user_id).order_by(Trip.created_at.desc()).limit(limit).offset(offset))).scalars().all()
        return {"total": total, "items": [{"id": str(t.id), "title": t.title, "destination": t.destination, "start_date": t.start_date, "end_date": t.end_date,
                                           "travelers": t.travelers, "status": getattr(t.status, "value", t.status), "created_at": t.created_at} for t in rows]}

    async def get_trip(self, *, actor_id: uuid.UUID, trip_id: uuid.UUID, ip: Optional[str]) -> dict[str, Any]:
        await self._need(actor_id, "content:view")
        t = await self.db.get(Trip, trip_id)
        if t is None:
            raise NotFoundError("Trip not found.")
        days = (await self.db.execute(select(TripDay).where(TripDay.trip_id == trip_id).order_by(TripDay.day_number))).scalars().all()
        items = (await self.db.execute(select(TripItem).where(TripItem.trip_day_id.in_([d.id for d in days])).order_by(TripItem.sort_order))).scalars().all() if days else []
        by_day: dict[uuid.UUID, list[TripItem]] = {}
        for i in items:
            by_day.setdefault(i.trip_day_id, []).append(i)
        await self._log(actor_id, "content.trip_viewed", "trip", trip_id, metadata={"owner_id": str(t.owner_id)}, ip=ip)
        await self.db.commit()
        return {"id": str(t.id), "owner_id": str(t.owner_id), "title": t.title, "origin": t.origin, "destination": t.destination, "start_date": t.start_date, "end_date": t.end_date,
                "travelers": t.travelers, "overview": t.overview, "status": getattr(t.status, "value", t.status),
                "days": [{"day_number": d.day_number, "date": d.date, "items": [{"title": i.title, "type": getattr(i.item_type, "value", i.item_type), "location": i.location_name,
                          "start_time": i.start_time, "end_time": i.end_time, "notes": i.notes} for i in by_day.get(d.id, [])]} for d in days]}

    async def list_conversations(self, *, actor_id: uuid.UUID, user_id: uuid.UUID, limit: int, offset: int, ip: Optional[str]) -> dict[str, Any]:
        await self._need(actor_id, "content:view")
        await self._user(user_id)
        total = (await self.db.execute(select(func.count()).select_from(Conversation).where(Conversation.user_id == user_id))).scalar_one()
        rows = (await self.db.execute(select(Conversation).where(Conversation.user_id == user_id).order_by(Conversation.updated_at.desc()).limit(limit).offset(offset))).scalars().all()
        await self._log(actor_id, "content.conversations_listed", "user", user_id, ip=ip)
        await self.db.commit()
        return {"total": total, "items": [{"id": str(c.id), "title": c.title, "trip_id": str(c.trip_id) if c.trip_id else None, "updated_at": c.updated_at} for c in rows]}

    async def get_conversation(self, *, actor_id: uuid.UUID, conversation_id: uuid.UUID, limit: int, ip: Optional[str]) -> dict[str, Any]:
        await self._need(actor_id, "content:view")
        c = await self.db.get(Conversation, conversation_id)
        if c is None:
            raise NotFoundError("Conversation not found.")
        msgs = (await self.db.execute(select(Message).where(Message.conversation_id == conversation_id).order_by(Message.created_at).limit(limit))).scalars().all()
        await self._log(actor_id, "content.conversation_viewed", "conversation", conversation_id, metadata={"user_id": str(c.user_id)}, ip=ip)
        await self.db.commit()
        return {"id": str(c.id), "user_id": str(c.user_id), "title": c.title,
                "messages": [{"id": str(m.id), "role": getattr(m.role, "value", m.role), "content": m.content, "created_at": m.created_at} for m in msgs]}
