"""
Moments: short videos and photos with likes, comments (text, voice, GIF), follows and a "For you" feed.

Every endpoint needs a signed-in account (guests cannot post or react). All but deleting your OWN content are behind the MOMENTS
feature flag, so an admin can switch the feature off in an incident while people can still remove what they posted.
Static paths (feed, users, gifs, comments, uploads) are declared before the /{moment_id} routes so they are never captured by them.
"""
from __future__ import annotations

import uuid
from typing import Optional

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_current_user, rate_limit, require_feature
from app.core.constants import FeatureFlag
from app.core.exceptions import ValidationAppError
from app.db.models.user import User
from app.db.session import get_db
from app.modules.moments.schemas import (
    CommentCreate, CommentOut, CommentPage, CreateMomentRequest, GifResults, MomentOut, MomentPage, ProfileOut, PublicMomentOut, ReportRequest,
    SignedUpload, SignUploadRequest, SoundItem, SoundResults, TranslateRequest, TranslationOut, UpdateMomentRequest, UserPage, ViewRequest,
)
from app.modules.moments.service import MomentsService
from app.providers.gif import giphy_provider
from app.providers.sound import jamendo_provider

router = APIRouter(prefix="/moments", tags=["Moments"])
_NO_CONTENT = status.HTTP_204_NO_CONTENT


# ------------------------------------------------------------------ uploads, create, feed (static paths first)
@router.post("/uploads/sign", response_model=SignedUpload,
             dependencies=[Depends(require_feature(FeatureFlag.MOMENTS)), Depends(rate_limit(bucket="moments:sign", max_requests=60, window_seconds=3600, per="user"))])
async def sign_upload(payload: SignUploadRequest, current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    return MomentsService(db).sign_upload(current_user, payload.kind, payload.purpose)


@router.post("", response_model=MomentOut, status_code=status.HTTP_201_CREATED,
             dependencies=[Depends(require_feature(FeatureFlag.MOMENTS)), Depends(rate_limit(bucket="moments:create", max_requests=30, window_seconds=3600, per="user"))])
async def create_moment(payload: CreateMomentRequest, current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    return await MomentsService(db).create_moment(current_user, payload)


@router.get("/feed", response_model=MomentPage,
            dependencies=[Depends(require_feature(FeatureFlag.MOMENTS)), Depends(rate_limit(bucket="moments:feed", max_requests=240, window_seconds=600, per="user"))])
async def get_feed(
    tab: str = Query("for_you", pattern="^(for_you|following)$"), limit: int = Query(8, ge=1, le=20), cursor: Optional[str] = None,
    exclude: Optional[str] = Query(None, description="Comma-separated ids already on screen (at most 60), so a fast scroller never sees repeats"),
    current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db),
):
    try:
        skip = [uuid.UUID(x) for x in (exclude or "").split(",") if x][:60]
    except ValueError as exc:
        raise ValidationAppError("Invalid exclude list.") from exc
    return await MomentsService(db).feed(current_user, tab=tab, limit=limit, cursor=cursor, exclude=skip)


@router.get("/gifs/search", response_model=GifResults,
            dependencies=[Depends(require_feature(FeatureFlag.MOMENTS)), Depends(rate_limit(bucket="moments:gifs", max_requests=120, window_seconds=600, per="user"))])
async def gif_search(q: str = Query(min_length=1, max_length=80), limit: int = Query(24, ge=1, le=50), offset: int = Query(0, ge=0, le=500), current_user: User = Depends(get_current_user)):
    return GifResults(items=await giphy_provider.search(q, limit=limit, offset=offset))


@router.get("/sounds/search", response_model=SoundResults,
            dependencies=[Depends(require_feature(FeatureFlag.MOMENTS)), Depends(rate_limit(bucket="moments:sounds", max_requests=120, window_seconds=600, per="user"))])
async def sound_search(q: str = Query(default="", max_length=80), limit: int = Query(24, ge=1, le=50), offset: int = Query(0, ge=0, le=500), current_user: User = Depends(get_current_user)):
    """Online sounds to put under a moment. Empty q = what is popular this week. `configured: false` means no provider key is set (device sounds still work)."""
    if not jamendo_provider.available():
        return SoundResults(items=[], configured=False)
    rows = await (jamendo_provider.search(q.strip(), limit=limit, offset=offset) if q.strip() else jamendo_provider.trending(limit=limit, offset=offset))
    return SoundResults(items=[SoundItem(**r) for r in rows])


@router.get("/gifs/trending", response_model=GifResults,
            dependencies=[Depends(require_feature(FeatureFlag.MOMENTS)), Depends(rate_limit(bucket="moments:gifs", max_requests=120, window_seconds=600, per="user"))])
async def gif_trending(limit: int = Query(24, ge=1, le=50), offset: int = Query(0, ge=0, le=500), current_user: User = Depends(get_current_user)):
    return GifResults(items=await giphy_provider.trending(limit=limit, offset=offset))


# ------------------------------------------------------------------ favourites and blocked people (static paths: before /{moment_id})
@router.get("/favorites", response_model=MomentPage, dependencies=[Depends(require_feature(FeatureFlag.MOMENTS))])
async def my_favorites(limit: int = Query(12, ge=1, le=30), cursor: Optional[str] = None, current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    return await MomentsService(db).favorites(current_user, limit=limit, cursor=cursor)


@router.get("/blocked", response_model=UserPage, dependencies=[Depends(require_feature(FeatureFlag.MOMENTS))])
async def my_blocked_people(limit: int = Query(30, ge=1, le=60), cursor: Optional[str] = None, current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    """The people you have blocked, newest first, so you can unblock them (DELETE /moments/users/{id}/block)."""
    return await MomentsService(db).blocked_people(current_user, limit=limit, cursor=cursor)


# ------------------------------------------------------------------ people
@router.get("/users/{user_id}", response_model=ProfileOut, dependencies=[Depends(require_feature(FeatureFlag.MOMENTS))])
async def get_profile(user_id: uuid.UUID, current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    return await MomentsService(db).profile(current_user, user_id, record_visit=True)


@router.get("/users/{user_id}/moments", response_model=MomentPage, dependencies=[Depends(require_feature(FeatureFlag.MOMENTS))])
async def get_user_moments(user_id: uuid.UUID, limit: int = Query(12, ge=1, le=30), cursor: Optional[str] = None, current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    return await MomentsService(db).user_moments(current_user, user_id, limit=limit, cursor=cursor)


@router.get("/users/{user_id}/followers", response_model=UserPage, dependencies=[Depends(require_feature(FeatureFlag.MOMENTS))])
async def get_followers(user_id: uuid.UUID, limit: int = Query(30, ge=1, le=60), cursor: Optional[str] = None, current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    return await MomentsService(db).people(current_user, user_id, kind="followers", limit=limit, cursor=cursor)


@router.get("/users/{user_id}/following", response_model=UserPage, dependencies=[Depends(require_feature(FeatureFlag.MOMENTS))])
async def get_following(user_id: uuid.UUID, limit: int = Query(30, ge=1, le=60), cursor: Optional[str] = None, current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    return await MomentsService(db).people(current_user, user_id, kind="following", limit=limit, cursor=cursor)


@router.post("/users/{user_id}/follow", response_model=ProfileOut,
             dependencies=[Depends(require_feature(FeatureFlag.MOMENTS)), Depends(rate_limit(bucket="moments:follow", max_requests=200, window_seconds=3600, per="user"))])
async def follow_user(user_id: uuid.UUID, current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    return await MomentsService(db).follow(current_user, user_id)


@router.delete("/users/{user_id}/follow", response_model=ProfileOut, dependencies=[Depends(require_feature(FeatureFlag.MOMENTS))])
async def unfollow_user(user_id: uuid.UUID, current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    return await MomentsService(db).unfollow(current_user, user_id)


@router.post("/users/{user_id}/block", status_code=_NO_CONTENT, response_class=Response, dependencies=[Depends(require_feature(FeatureFlag.MOMENTS))])
async def block_user(user_id: uuid.UUID, current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    await MomentsService(db).block(current_user, user_id, on=True)
    return Response(status_code=_NO_CONTENT)


@router.delete("/users/{user_id}/block", status_code=_NO_CONTENT, response_class=Response, dependencies=[Depends(require_feature(FeatureFlag.MOMENTS))])
async def unblock_user(user_id: uuid.UUID, current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    await MomentsService(db).block(current_user, user_id, on=False)
    return Response(status_code=_NO_CONTENT)


# ------------------------------------------------------------------ comments by id
@router.delete("/comments/{comment_id}", status_code=_NO_CONTENT, response_class=Response)
async def delete_comment(comment_id: uuid.UUID, current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    """Your own comment, or any comment on your own moment. Not behind the feature flag: removing content must always work."""
    await MomentsService(db).delete_comment(current_user, comment_id)
    return Response(status_code=_NO_CONTENT)


@router.post("/comments/{comment_id}/like", response_model=CommentOut, dependencies=[Depends(require_feature(FeatureFlag.MOMENTS)), Depends(rate_limit(bucket="moments:like", max_requests=600, window_seconds=3600, per="user"))])
async def like_comment(comment_id: uuid.UUID, current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    return await MomentsService(db).like_comment(current_user, comment_id, like=True)


@router.delete("/comments/{comment_id}/like", response_model=CommentOut, dependencies=[Depends(require_feature(FeatureFlag.MOMENTS))])
async def unlike_comment(comment_id: uuid.UUID, current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    return await MomentsService(db).like_comment(current_user, comment_id, like=False)


# ------------------------------------------------------------------ one moment
@router.get("/{moment_id}", response_model=MomentOut, dependencies=[Depends(require_feature(FeatureFlag.MOMENTS))])
async def get_moment(moment_id: uuid.UUID, current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    return await MomentsService(db).get_moment(current_user, moment_id)


@router.patch("/{moment_id}", response_model=MomentOut, dependencies=[Depends(require_feature(FeatureFlag.MOMENTS)), Depends(rate_limit(bucket="moments:edit", max_requests=60, window_seconds=3600, per="user"))])
async def update_moment(moment_id: uuid.UUID, payload: UpdateMomentRequest, current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    return await MomentsService(db).update_moment(current_user, moment_id, payload)


@router.delete("/{moment_id}", status_code=_NO_CONTENT, response_class=Response)
async def delete_moment(moment_id: uuid.UUID, current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    """Not behind the feature flag: you can always remove what you posted."""
    await MomentsService(db).delete_moment(current_user, moment_id)
    return Response(status_code=_NO_CONTENT)


@router.post("/{moment_id}/reveal", response_model=MomentOut,
             dependencies=[Depends(require_feature(FeatureFlag.MOMENTS)), Depends(rate_limit(bucket="moments:reveal", max_requests=300, window_seconds=3600, per="user"))])
async def reveal_moment(moment_id: uuid.UUID, current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    """The viewer chose to see a sensitive moment: returns the real (un-blurred) media."""
    return await MomentsService(db).get_moment(current_user, moment_id, reveal=True)


@router.post("/{moment_id}/like", response_model=MomentOut, dependencies=[Depends(require_feature(FeatureFlag.MOMENTS)), Depends(rate_limit(bucket="moments:like", max_requests=600, window_seconds=3600, per="user"))])
async def like_moment(moment_id: uuid.UUID, current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    return await MomentsService(db).like(current_user, moment_id)


@router.delete("/{moment_id}/like", response_model=MomentOut, dependencies=[Depends(require_feature(FeatureFlag.MOMENTS))])
async def unlike_moment(moment_id: uuid.UUID, current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    return await MomentsService(db).unlike(current_user, moment_id)


@router.post("/{moment_id}/view", status_code=_NO_CONTENT, response_class=Response,
             dependencies=[Depends(require_feature(FeatureFlag.MOMENTS)), Depends(rate_limit(bucket="moments:view", max_requests=1200, window_seconds=3600, per="user"))])
async def record_view(moment_id: uuid.UUID, payload: ViewRequest, current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    await MomentsService(db).record_view(current_user, moment_id, watched_ms=payload.watched_ms, completed=payload.completed)
    return Response(status_code=_NO_CONTENT)


@router.post("/{moment_id}/share", status_code=_NO_CONTENT, response_class=Response,
             dependencies=[Depends(require_feature(FeatureFlag.MOMENTS)), Depends(rate_limit(bucket="moments:share", max_requests=120, window_seconds=3600, per="user"))])
async def share_moment(moment_id: uuid.UUID, current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    await MomentsService(db).share(current_user, moment_id)
    return Response(status_code=_NO_CONTENT)


@router.post("/{moment_id}/report", status_code=_NO_CONTENT, response_class=Response,
             dependencies=[Depends(require_feature(FeatureFlag.MOMENTS)), Depends(rate_limit(bucket="moments:report", max_requests=30, window_seconds=3600, per="user"))])
async def report_moment(moment_id: uuid.UUID, payload: ReportRequest, current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    await MomentsService(db).report(current_user, moment_id, reason=payload.reason, details=payload.details, comment_id=payload.comment_id)
    return Response(status_code=_NO_CONTENT)


@router.get("/{moment_id}/comments", response_model=CommentPage, dependencies=[Depends(require_feature(FeatureFlag.MOMENTS))])
async def list_comments(
    moment_id: uuid.UUID, parent_id: Optional[uuid.UUID] = None, sort: str = Query("top", pattern="^(top|new)$"), limit: int = Query(20, ge=1, le=50), cursor: Optional[str] = None,
    current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db),
):
    return await MomentsService(db).list_comments(current_user, moment_id, parent_id=parent_id, sort=sort, limit=limit, cursor=cursor)


@router.post("/{moment_id}/comments", response_model=CommentOut, status_code=status.HTTP_201_CREATED,
             dependencies=[Depends(require_feature(FeatureFlag.MOMENTS)), Depends(rate_limit(bucket="moments:comment", max_requests=60, window_seconds=3600, per="user"))])
async def add_comment(moment_id: uuid.UUID, payload: CommentCreate, current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    return await MomentsService(db).add_comment(current_user, moment_id, payload)


# ------------------------------------------------------------------ favourite, translate, public preview
@router.post("/{moment_id}/favorite", response_model=MomentOut, dependencies=[Depends(require_feature(FeatureFlag.MOMENTS)), Depends(rate_limit(bucket="moments:favorite", max_requests=120, window_seconds=600, per="user"))])
async def favorite_moment(moment_id: uuid.UUID, current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    return await MomentsService(db).favorite(current_user, moment_id, on=True)


@router.delete("/{moment_id}/favorite", response_model=MomentOut, dependencies=[Depends(require_feature(FeatureFlag.MOMENTS))])
async def unfavorite_moment(moment_id: uuid.UUID, current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    return await MomentsService(db).favorite(current_user, moment_id, on=False)


@router.post("/{moment_id}/translate", response_model=TranslationOut,
             dependencies=[Depends(require_feature(FeatureFlag.MOMENTS)), Depends(rate_limit(bucket="moments:translate", max_requests=60, window_seconds=300, per="user"))])
async def translate_moment(moment_id: uuid.UUID, payload: TranslateRequest, current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    """The post's words in the reader's language. The original text is untouched; the result is cached, so a popular post is translated once per language."""
    return await MomentsService(db).translate(current_user, moment_id, payload.target)


@router.get("/{moment_id}/public", response_model=PublicMomentOut, dependencies=[Depends(rate_limit(bucket="moments:public", max_requests=120, window_seconds=300))])
async def public_moment(moment_id: uuid.UUID, db: AsyncSession = Depends(get_db)):
    """No sign-in. Powers the link preview and the landing page of a shared moment. Only public, published, non-sensitive moments; everything else is 404."""
    return await MomentsService(db).public_preview(moment_id)
