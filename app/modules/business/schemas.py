from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Literal, Optional

from pydantic import BaseModel, EmailStr, Field, field_validator, model_validator

Kind = Literal["stay", "tours", "transport", "dining", "other"]
Https = Field(default=None, max_length=500, pattern=r"^https://")


def _clean(value: str) -> str:
    if not value.strip():
        raise ValueError("This cannot be blank.")
    return value.strip()


class Branch(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    address: str = Field(..., min_length=1, max_length=255)


class BusinessBody(BaseModel):
    name: str = Field(..., min_length=2, max_length=160)
    kind: Kind
    city: str = Field(..., min_length=1, max_length=120)
    country: str = Field(..., min_length=2, max_length=80)
    description: Optional[str] = Field(default=None, max_length=4000)
    address: Optional[str] = Field(default=None, max_length=255)
    phone: Optional[str] = Field(default=None, max_length=32)
    email: Optional[EmailStr] = None
    website: Optional[str] = Https
    opening_hours: Optional[str] = Field(default=None, max_length=300)
    amenities: list[str] = Field(default_factory=list, max_length=40)
    logo_url: Optional[str] = Https
    cover_url: Optional[str] = Https
    video_url: Optional[str] = Https
    registration_number: Optional[str] = Field(default=None, max_length=60)
    document_url: Optional[str] = Https
    branches: list[Branch] = Field(default_factory=list, max_length=30)

    _not_blank = field_validator("name", "city", "country")(_clean)


class PublicBusiness(BaseModel):
    id: uuid.UUID
    name: str
    slug: str
    kind: str
    city: str
    country: str
    description: Optional[str] = None
    address: Optional[str] = None
    phone: Optional[str] = None
    email: Optional[str] = None
    website: Optional[str] = None
    opening_hours: Optional[str] = None
    amenities: list[str] = []
    logo_url: Optional[str] = None
    cover_url: Optional[str] = None
    video_url: Optional[str] = None
    branches: list[dict] = []

    model_config = {"from_attributes": True}


class MyBusiness(PublicBusiness):
    status: str
    review_note: Optional[str] = None
    registration_number: Optional[str] = None
    document_url: Optional[str] = None
    role: str = "owner"


class ListingBody(BaseModel):
    title: str = Field(..., min_length=2, max_length=160)
    category: str = Field(default="other", max_length=30)
    description: Optional[str] = Field(default=None, max_length=4000)
    price_minor: int = Field(..., ge=0, le=10**12)
    currency: str = Field(default="NGN", pattern=r"^[A-Z]{3}$")
    price_unit: Literal["night", "person", "unit"]
    capacity: int = Field(default=1, ge=1, le=500)
    quantity: int = Field(default=1, ge=1, le=10_000)
    cancellation_policy: Optional[str] = Field(default=None, max_length=500)
    image_urls: list[str] = Field(default_factory=list, max_length=12)
    closed_dates: list[date] = Field(default_factory=list, max_length=366)
    active: bool = True
    free_cancel_days: Optional[int] = Field(default=None, ge=0, le=60)

    _not_blank = field_validator("title")(_clean)

    @field_validator("image_urls")
    @classmethod
    def https_only(cls, value: list[str]) -> list[str]:
        if any(not v.startswith("https://") or len(v) > 500 for v in value):
            raise ValueError("Image links must start with https://")
        return value


class ListingResponse(ListingBody):
    id: uuid.UUID
    business_id: uuid.UUID
    closed_dates: list[str] = []

    model_config = {"from_attributes": True}


class BookingRequest(BaseModel):
    listing_id: uuid.UUID
    start_date: date
    end_date: Optional[date] = None
    guests: int = Field(default=1, ge=1, le=500)
    units: int = Field(default=1, ge=1, le=100)
    message: Optional[str] = Field(default=None, max_length=1000)

    @model_validator(mode="after")
    def order(self):
        if self.end_date is not None and self.end_date <= self.start_date:
            raise ValueError("The end date must be after the start date.")
        return self


class ActionRequest(BaseModel):
    action: str = Field(..., max_length=12)
    note: Optional[str] = Field(default=None, max_length=1000)


class MessageRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=1000)

    _not_blank = field_validator("text")(_clean)


class EventResponse(BaseModel):
    kind: str
    text: str
    from_business: bool
    created_at: datetime

    model_config = {"from_attributes": True}


class BookingResponse(BaseModel):
    id: uuid.UUID
    reference: str
    status: str
    listing_title: str
    business_name: str
    customer_name: Optional[str] = None
    customer_email: Optional[str] = None
    start_date: date
    end_date: date
    guests: int
    units: int
    total_minor: int
    commission_minor: Optional[int] = None
    currency: str
    actions: list[str]
    can_review: bool = False
    payment_status: Optional[str] = None
    ticket_code: Optional[str] = None
    free_cancel_until: Optional[date] = None
    listing_id: Optional[uuid.UUID] = None


class MemberRequest(BaseModel):
    email: EmailStr
    role: Literal["manager", "staff"]


class MemberResponse(BaseModel):
    user_id: uuid.UUID
    name: str
    email: str
    role: str


class AssistRequest(BaseModel):
    title: str = Field(..., min_length=2, max_length=160)
    notes: str = Field(default="", max_length=1500)


class ReviewBody(BaseModel):
    rating: int = Field(..., ge=1, le=5)
    text: Optional[str] = Field(default=None, max_length=1500)


class ReviewReply(BaseModel):
    reply: str = Field(..., min_length=1, max_length=1000)


class PayoutRequest(BaseModel):
    currency: str = Field(..., pattern=r"^[A-Z]{3}$")
    amount_minor: int = Field(..., gt=0)
    transfer_reference: str = Field(..., min_length=3, max_length=16)


class ReviewRequest(BaseModel):
    decision: Literal["approve", "reject", "suspend"]
    note: Optional[str] = Field(default=None, max_length=1000)
