from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator, model_validator

Visibility = Literal["public", "followers", "private"]


class SignUploadRequest(BaseModel):
    kind: Literal["image", "video", "audio"]
    purpose: Literal["voice", "sound"] = "voice"      # a voice comment is short; a moment's sound can run to MOMENTS_MAX_SOUND_SECONDS


class SignedUpload(BaseModel):
    upload_url: str
    api_key: str
    cloud_name: str
    resource_type: str
    public_id: str
    allowed_formats: str
    timestamp: int
    signature: str
    max_bytes: int
    max_seconds: Optional[int] = None


class MediaEdits(BaseModel):
    """Non-destructive edits, applied when the media is delivered: the original upload is never changed."""
    filter: Literal["none", "vivid", "warm", "cool", "fade", "mono", "noir", "sepia"] = "none"
    trim: Optional[list[float]] = Field(default=None, min_length=2, max_length=2)      # [start_s, end_s] of a video
    mute: bool = False
    cover_s: Optional[float] = Field(default=None, ge=0)                                  # which second of a video is the cover image


class MediaRef(BaseModel):
    """What Cloudinary returned after the browser uploaded the file. Sizes and durations sent here are NOT trusted: the server re-reads them."""
    public_id: str = Field(min_length=10, max_length=255)
    kind: Literal["image", "video"]
    version: Optional[int] = None
    signature: Optional[str] = Field(default=None, max_length=128)
    edits: Optional[MediaEdits] = None


class SoundRef(BaseModel):
    """A sound for the moment: an uploaded audio file (public_id) or an online track (url from the sound search)."""
    source: Literal["upload", "online"]
    public_id: Optional[str] = Field(default=None, max_length=255)
    version: Optional[int] = None
    signature: Optional[str] = Field(default=None, max_length=128)
    url: Optional[str] = Field(default=None, max_length=600)
    title: Optional[str] = Field(default=None, max_length=160)
    start_s: float = Field(default=0, ge=0, le=3600)
    volume: int = Field(default=100, ge=0, le=100)

    @model_validator(mode="after")
    def _one_source(self):
        if self.source == "upload" and not self.public_id:
            raise ValueError("An uploaded sound needs its upload.")
        if self.source == "online" and not self.url:
            raise ValueError("An online sound needs its link.")
        return self


class SoundOut(BaseModel):
    url: str
    title: Optional[str] = None
    source: str
    start_s: float = 0
    volume: int = 100


class SoundItem(BaseModel):
    id: str
    title: str
    artist: str = ""
    duration_s: float = 0
    url: str
    cover_url: Optional[str] = None


class SoundResults(BaseModel):
    items: list[SoundItem]
    configured: bool = True


class CreateMomentRequest(BaseModel):
    caption: Optional[str] = Field(default=None, max_length=2200)
    media: list[MediaRef] = Field(default_factory=list, max_length=10)      # may be empty: a post can be words only
    place_name: Optional[str] = Field(default=None, max_length=160)
    place_lat: Optional[float] = Field(default=None, ge=-90, le=90)
    place_lng: Optional[float] = Field(default=None, ge=-180, le=180)
    destination: Optional[str] = Field(default=None, max_length=160)
    country_code: Optional[str] = Field(default=None, min_length=2, max_length=2)
    trip_id: Optional[uuid.UUID] = None
    language: Optional[str] = Field(default=None, max_length=10)
    visibility: Visibility = "public"
    allow_comments: bool = True
    sound: Optional[SoundRef] = None

    @field_validator("country_code")
    @classmethod
    def _upper(cls, v):
        return v.upper() if v else v

    @model_validator(mode="after")
    def _something_to_post(self):
        if not self.media and not (self.caption or "").strip():
            raise ValueError("Add some words, a photo or a video.")
        return self


class UpdateMomentRequest(BaseModel):
    caption: Optional[str] = Field(default=None, max_length=2200)
    visibility: Optional[Visibility] = None
    allow_comments: Optional[bool] = None
    place_name: Optional[str] = Field(default=None, max_length=160)


class ViewRequest(BaseModel):
    watched_ms: int = Field(ge=0, le=3_600_000)
    completed: bool = False


class AuthorOut(BaseModel):
    id: uuid.UUID
    username: str
    display_name: str
    avatar_url: Optional[str] = None
    is_following: bool = False


class MediaOut(BaseModel):
    kind: str
    width: Optional[int] = None
    height: Optional[int] = None
    duration_s: Optional[float] = None
    url: Optional[str] = None          # withheld (null) while a sensitive item is still hidden
    hls_url: Optional[str] = None
    poster_url: Optional[str] = None
    thumb_url: Optional[str] = None


class MomentOut(BaseModel):
    id: uuid.UUID
    author: AuthorOut
    caption: Optional[str] = None
    hashtags: list[str] = []
    place_name: Optional[str] = None
    place_lat: Optional[float] = None
    place_lng: Optional[float] = None
    language: Optional[str] = None
    destination: Optional[str] = None
    country_code: Optional[str] = None
    media: list[MediaOut] = []
    sound: Optional[SoundOut] = None
    visibility: str
    status: Optional[str] = None       # only shown to the author
    sensitive: bool = False
    sensitive_labels: list[str] = []
    allow_comments: bool = True
    like_count: int = 0
    comment_count: int = 0
    view_count: int = 0
    share_count: int = 0
    liked_by_me: bool = False
    favorited_by_me: bool = False
    is_mine: bool = False
    published_at: Optional[datetime] = None
    created_at: datetime


class MomentPage(BaseModel):
    items: list[MomentOut]
    next_cursor: Optional[str] = None


class CommentCreate(BaseModel):
    kind: Literal["text", "voice", "gif"] = "text"
    body: Optional[str] = Field(default=None, max_length=1000)
    audio_public_id: Optional[str] = Field(default=None, max_length=255)
    gif_id: Optional[str] = Field(default=None, max_length=64)
    gif_url: Optional[str] = Field(default=None, max_length=500)
    parent_id: Optional[uuid.UUID] = None


class CommentOut(BaseModel):
    id: uuid.UUID
    moment_id: uuid.UUID
    parent_id: Optional[uuid.UUID] = None
    author: AuthorOut
    kind: str
    body: Optional[str] = None
    audio_url: Optional[str] = None
    audio_duration_s: Optional[float] = None
    gif_url: Optional[str] = None
    like_count: int = 0
    reply_count: int = 0
    liked_by_me: bool = False
    is_mine: bool = False
    created_at: datetime


class CommentPage(BaseModel):
    items: list[CommentOut]
    next_cursor: Optional[str] = None


class ProfileOut(BaseModel):
    user: AuthorOut
    followers: int
    following: int
    moments: int
    likes: int
    visitors: int = 0           # different people who have looked at this profile
    is_me: bool
    is_blocked: bool = False


class UserPage(BaseModel):
    items: list[AuthorOut]
    next_cursor: Optional[str] = None


class ReportRequest(BaseModel):
    reason: Literal["sexual", "violence", "hate", "spam", "self_harm", "misleading", "other"]
    details: Optional[str] = Field(default=None, max_length=500)
    comment_id: Optional[uuid.UUID] = None


class GifItem(BaseModel):
    id: str
    title: str = ""
    url: str
    preview_url: str
    width: int = 0
    height: int = 0


class GifResults(BaseModel):
    items: list[GifItem]


class HeldMomentItem(BaseModel):
    id: uuid.UUID
    author: AuthorOut
    caption: Optional[str] = None
    status: str
    labels: list[str] = []
    escalated: bool = False
    open_reports: int = 0
    preview_urls: list[str] = []
    created_at: datetime


class HeldMomentPage(BaseModel):
    items: list[HeldMomentItem]
    total: int


class ResolveMomentRequest(BaseModel):
    action: Literal["approve", "remove"]
    note: Optional[str] = Field(default=None, max_length=500)


class TranslateRequest(BaseModel):
    target: str = Field(min_length=2, max_length=10, description="Language code to translate into, e.g. 'fr'.")


class TranslationOut(BaseModel):
    text: str
    source_language: Optional[str] = None
    target_language: str
    translated: bool = True          # False when the post is already in the requested language


class PublicMomentOut(BaseModel):
    """What anyone may see of a PUBLISHED, public, non-sensitive moment without signing in: enough for a link preview and a landing page."""
    id: uuid.UUID
    caption: Optional[str] = None
    author_name: str
    username: str
    avatar_url: Optional[str] = None
    place_name: Optional[str] = None
    image_url: Optional[str] = None
    is_video: bool = False
    like_count: int = 0
