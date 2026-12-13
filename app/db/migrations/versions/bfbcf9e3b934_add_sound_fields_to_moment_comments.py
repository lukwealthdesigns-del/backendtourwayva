
"""Add sound fields to moment comments

Revision ID: bfbcf9e3b934
Revises: 0038_moment_sound
Create Date: 2026-12-13 09:51:06.107331
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "bfbcf9e3b934"
down_revision: Union[str, None] = "0038_moment_sound"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "moment_comments",
        sa.Column("sound_public_id", sa.String(length=255), nullable=True),
    )

    op.add_column(
        "moment_comments",
        sa.Column("sound_url", sa.String(length=600), nullable=True),
    )

    op.add_column(
        "moment_comments",
        sa.Column("sound_title", sa.String(length=160), nullable=True),
    )

    op.add_column(
        "moment_comments",
        sa.Column("sound_source", sa.String(length=12), nullable=True),
    )

    op.add_column(
        "moment_comments",
        sa.Column(
            "sound_start_s",
            sa.Float(),
            nullable=False,
            server_default="0",
        ),
    )

    op.add_column(
        "moment_comments",
        sa.Column(
            "sound_volume",
            sa.Integer(),
            nullable=False,
            server_default="100",
        ),
    )


def downgrade() -> None:
    op.drop_column("moment_comments", "sound_volume")
    op.drop_column("moment_comments", "sound_start_s")
    op.drop_column("moment_comments", "sound_source")
    op.drop_column("moment_comments", "sound_title")
    op.drop_column("moment_comments", "sound_url")
    op.drop_column("moment_comments", "sound_public_id")
