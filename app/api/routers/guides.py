"""Guides: browse, read, post, like, report."""
from __future__ import annotations

import uuid
from typing import Literal, Optional

from fastapi import APIRouter, Depends, Query, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import and_, delete, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_current_user, rate_limit, require_admin_permission, require_feature
from app.core.config import settings
from app.core.constants import FeatureFlag
from app.core.exceptions import ForbiddenError, NotFoundError, ValidationAppError
from app.db.models.business import Business, Listing
from app.db.models.guide import Guide, GuideLike, GuideReport, GuideView
from app.db.models.moment import UserBlock, UserFollow
from app.db.models.user import User
from app.db.session import get_db
from app.modules.guides import service
from app.modules.moments import media as md

router = APIRouter(prefix="/guides", tags=["guides"], dependencies=[Depends(require_feature(FeatureFlag.MOMENTS))])
admin_router = APIRouter(prefix="/admin/guides", tags=["admin"])

Category = Literal["city", "food", "beach", "culture", "nature", "nightlife", "budget", "family"]
PAGE = 12


class Image(BaseModel):
    public_id: str = Field(..., max_length=300)
    version: int
    signature: str = Field(..., max_length=128)


class GuideBody(BaseModel):
    title: str = Field(..., min_length=4, max_length=140)
    place: str = Field(..., min_length=2, max_length=160)
    category: Category
    summary: str = Field(..., min_length=20, max_length=600)
    tips: Optional[str] = Field(default=None, max_length=4000)
    food: Optional[str] = Field(default=None, max_length=4000)
    places: Optional[str] = Field(default=None, max_length=4000)
    images: list[Image] = Field(default_factory=list, max_length=10)
    listing_id: Optional[uuid.UUID] = None

    @field_validator("title", "place", "summary")
    @classmethod
    def trimmed(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("This cannot be blank.")
        return value.strip()


async def _present(db: AsyncSession, guides: list[Guide], user: User) -> list[dict]:
    if not guides:
        return []
    ids, authors = [g.id for g in guides], {g.author_id for g in guides}
    names = {r.id: r for r in (await db.execute(select(User.id, User.first_name, User.username, User.avatar_url).where(User.id.in_(authors)))).all()}
    liked = set((await db.execute(select(GuideLike.guide_id).where(GuideLike.user_id == user.id, GuideLike.guide_id.in_(ids)))).scalars())
    following = set((await db.execute(select(UserFollow.followee_id).where(UserFollow.follower_id == user.id, UserFollow.followee_id.in_(authors)))).scalars())
    links = {}
    listing_ids = [g.listing_id for g in guides if g.listing_id]
    if listing_ids:
        rows = await db.execute(select(Listing.id, Listing.title, Business.slug).join(Business, Business.id == Listing.business_id)
                                .where(Listing.id.in_(listing_ids), Listing.active.is_(True), Business.status == "approved"))
        links = {i: {"title": t, "slug": s} for i, t, s in rows.all()}
    return [{
        "id": g.id, "title": g.title, "place": g.place, "category": g.category, "summary": g.summary, "tips": g.tips, "food": g.food,
        "places": g.places, "images": service.image_urls(g), "likes": g.like_count, "views": g.view_count, "status": g.status,
        "created_at": g.created_at, "liked": g.id in liked, "bookable": links.get(g.listing_id),
        "author": {"id": g.author_id, "name": names[g.author_id].first_name or names[g.author_id].username,
                   "avatar_url": names[g.author_id].avatar_url, "following": g.author_id in following, "is_me": g.author_id == user.id},
    } for g in guides]


def _visible(user_id: uuid.UUID):
    blocked = select(UserBlock.blocked_id).where(UserBlock.blocker_id == user_id)
    blockers = select(UserBlock.blocker_id).where(UserBlock.blocked_id == user_id)
    return and_(or_(Guide.status == "published", Guide.author_id == user_id), Guide.status != "removed",
                Guide.author_id.not_in(blocked), Guide.author_id.not_in(blockers))


async def _one(db: AsyncSession, guide_id: uuid.UUID, user_id: uuid.UUID) -> Guide:
    guide = await db.scalar(select(Guide).where(Guide.id == guide_id, _visible(user_id)))
    if guide is None:
        raise NotFoundError("Guide not found.")
    return guide


@router.get("")
async def browse(category: Optional[Category] = None, q: Optional[str] = Query(default=None, max_length=80),
                 sort: Literal["newest", "popular"] = "newest", offset: int = Query(default=0, ge=0, le=2000),
                 user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    query = select(Guide).where(_visible(user.id))
    if category:
        query = query.where(Guide.category == category)
    if q and q.strip():
        term = "%" + q.strip().replace("%", "").replace("_", "") + "%"
        query = query.where(or_(Guide.place.ilike(term), Guide.title.ilike(term)))
    order = (Guide.like_count.desc(), Guide.view_count.desc()) if sort == "popular" else (Guide.created_at.desc(),)
    rows = list((await db.execute(query.order_by(*order, Guide.id).offset(offset).limit(PAGE + 1))).scalars())
    return {"items": await _present(db, rows[:PAGE], user), "next_offset": offset + PAGE if len(rows) > PAGE else None}


@router.post("", status_code=status.HTTP_201_CREATED,
             dependencies=[Depends(rate_limit(bucket="guides:create", max_requests=10, window_seconds=3600, per="user"))])
async def create(payload: GuideBody, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    for image in payload.images:
        # Only files this person uploaded, confirmed by the storage provider's own signature.
        if not (md.owns_public_id(image.public_id, settings.CLOUDINARY_MOMENTS_FOLDER, user.id)
                and md.verify_upload_response(public_id=image.public_id, version=image.version, signature=image.signature,
                                              api_secret=settings.CLOUDINARY_API_SECRET or "")):
            raise ValidationAppError("One of the photos could not be verified. Upload it again.")
    if payload.listing_id and not await db.scalar(select(Listing.id).join(Business, Business.id == Listing.business_id)
                                                  .where(Listing.id == payload.listing_id, Business.status == "approved")):
        raise ValidationAppError("That listing is not available to link.")
    data = payload.model_dump(exclude={"images"})
    guide = Guide(author_id=user.id, images=[{"public_id": i.public_id, "version": i.version} for i in payload.images], **data)
    db.add(guide)
    await db.commit()
    await service.moderate(db, guide)
    return (await _present(db, [guide], user))[0]


@router.get("/{guide_id}")
async def read(guide_id: uuid.UUID, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    guide = await _one(db, guide_id, user.id)
    if guide.author_id != user.id and guide.status == "published":
        seen = await db.execute(insert(GuideView).values(id=uuid.uuid4(), guide_id=guide.id, user_id=user.id)
                                .on_conflict_do_nothing(constraint="uq_guide_view"))
        if seen.rowcount:
            await db.execute(update(Guide).where(Guide.id == guide.id).values(view_count=Guide.view_count + 1))
        await db.commit()
        await db.refresh(guide)
    return (await _present(db, [guide], user))[0]


async def _like(db: AsyncSession, guide: Guide, user_id: uuid.UUID, on: bool) -> dict:
    if on:
        done = await db.execute(insert(GuideLike).values(id=uuid.uuid4(), guide_id=guide.id, user_id=user_id)
                                .on_conflict_do_nothing(constraint="uq_guide_like"))
    else:
        done = await db.execute(delete(GuideLike).where(GuideLike.guide_id == guide.id, GuideLike.user_id == user_id))
    if done.rowcount:
        await db.execute(update(Guide).where(Guide.id == guide.id).values(like_count=Guide.like_count + (1 if on else -1)))
    await db.commit()
    await db.refresh(guide)
    return {"liked": on, "likes": guide.like_count}


@router.post("/{guide_id}/like", dependencies=[Depends(rate_limit(bucket="guides:like", max_requests=240, window_seconds=3600, per="user"))])
async def like(guide_id: uuid.UUID, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    return await _like(db, await _one(db, guide_id, user.id), user.id, True)


@router.delete("/{guide_id}/like")
async def unlike(guide_id: uuid.UUID, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    return await _like(db, await _one(db, guide_id, user.id), user.id, False)


class ReportBody(BaseModel):
    reason: str = Field(..., min_length=3, max_length=300)


@router.post("/{guide_id}/report", status_code=status.HTTP_204_NO_CONTENT,
             dependencies=[Depends(rate_limit(bucket="guides:report", max_requests=20, window_seconds=3600, per="user"))])
async def report(guide_id: uuid.UUID, payload: ReportBody, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    guide = await _one(db, guide_id, user.id)
    if guide.author_id == user.id:
        raise ValidationAppError("You cannot report your own guide.")
    await db.execute(insert(GuideReport).values(id=uuid.uuid4(), guide_id=guide.id, user_id=user.id, reason=payload.reason)
                     .on_conflict_do_nothing(constraint="uq_guide_report"))
    if await db.scalar(select(func.count()).select_from(GuideReport).where(GuideReport.guide_id == guide.id)) >= 3:
        guide.status = "held"          # hidden until a moderator looks
    await db.commit()


@router.delete("/{guide_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove(guide_id: uuid.UUID, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    guide = await _one(db, guide_id, user.id)
    if guide.author_id != user.id:
        raise ForbiddenError("Only the author can delete a guide.")
    await db.delete(guide)
    await db.commit()


class Decision(BaseModel):
    status: Literal["published", "removed"]


@admin_router.get("", dependencies=[Depends(require_admin_permission("moderation:manage"))])
async def held(user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    rows = await db.execute(select(Guide).where(Guide.status.in_(("held", "pending"))).order_by(Guide.created_at).limit(100))
    return await _present(db, list(rows.scalars()), user)


@admin_router.post("/{guide_id}", dependencies=[Depends(require_admin_permission("moderation:manage"))])
async def decide(guide_id: uuid.UUID, payload: Decision, db: AsyncSession = Depends(get_db)):
    guide = await db.get(Guide, guide_id)
    if guide is None:
        raise NotFoundError("Guide not found.")
    guide.status = payload.status
    if payload.status == "published":
        await db.execute(delete(GuideReport).where(GuideReport.guide_id == guide.id))
    await db.commit()
    return {"status": guide.status}
