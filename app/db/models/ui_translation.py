"""Interface translations for languages that are not bundled with the app (see app/modules/i18n)."""
from __future__ import annotations

from datetime import datetime
from typing import Optional

from sqlalchemy import JSON, Boolean, DateTime, Integer, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class UiTranslationSource(Base):
    """The English interface text, pushed by CI/an admin (never by a browser). One row, id = 1."""
    __tablename__ = "ui_translation_source"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    bundle: Mapped[dict] = mapped_column(JSON, nullable=False)
    hash: Mapped[str] = mapped_column(String(64), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class UiTranslation(Base):
    __tablename__ = "ui_translations"

    language: Mapped[str] = mapped_column(String(12), primary_key=True)
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="pending", server_default="pending")     # pending | generating | ready | failed
    bundle: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)          # FLAT: { "common.cancel": "..." }, machine output that passed validation
    src: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)             # per-key hash of the English text each translation was made from
    overrides: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)       # corrections by editors: always win over the machine text
    reviewed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    source_hash: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)     # null = incomplete: retried later
    model: Mapped[Optional[str]] = mapped_column(String(60), nullable=True)
    error: Mapped[Optional[str]] = mapped_column(String(300), nullable=True)
    started_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    generated_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
