"""Interface translations for languages beyond the bundled ones.

Revision ID: 0033_ui_translations
Revises: 0032_moment_edits_notifs
Create Date: 2026-12-07

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0033_ui_translations"
down_revision: Union[str, None] = "0032_moment_edits_notifs"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "ui_translation_source",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("bundle", sa.JSON(), nullable=False),
        sa.Column("hash", sa.String(64), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_table(
        "ui_translations",
        sa.Column("language", sa.String(12), primary_key=True),
        sa.Column("status", sa.String(12), nullable=False, server_default="pending"),
        sa.Column("bundle", sa.JSON(), nullable=False),
        sa.Column("src", sa.JSON(), nullable=False),
        sa.Column("overrides", sa.JSON(), nullable=False),
        sa.Column("reviewed", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("source_hash", sa.String(64)),
        sa.Column("model", sa.String(60)),
        sa.Column("error", sa.String(300)),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("generated_at", sa.DateTime(timezone=True)),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_ui_translations_started_at", "ui_translations", ["started_at"])


def downgrade() -> None:
    op.drop_table("ui_translations")
    op.drop_table("ui_translation_source")
