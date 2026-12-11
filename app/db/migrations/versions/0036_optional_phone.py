"""Phone number becomes optional: two-step sign-up lets people add it later (or never).

Revision ID: 0036_optional_phone
Revises: 0035_moments_v2
Create Date: 2026-12-11

The unique index on ``phone_number_e164`` stays: PostgreSQL allows any number of NULLs in a unique index, so
accounts without a phone do not collide with each other.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0036_optional_phone"
down_revision: Union[str, None] = "0035_moments_v2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.alter_column("users", "phone_number_e164", existing_type=sa.String(length=20), nullable=True)
    op.alter_column("users", "phone_country_code", existing_type=sa.String(length=4), nullable=True)
    op.alter_column("users", "phone_region_code", existing_type=sa.String(length=4), nullable=True)


def downgrade() -> None:
    # Give accounts without a phone a unique, obviously-fake placeholder so the NOT NULL constraints can return.
    op.execute(
        "UPDATE users SET phone_number_e164 = 'unset:' || substr(replace(id::text, '-', ''), 1, 12) "
        "WHERE phone_number_e164 IS NULL"
    )
    op.execute("UPDATE users SET phone_country_code = '0' WHERE phone_country_code IS NULL")
    op.execute("UPDATE users SET phone_region_code = 'ZZ' WHERE phone_region_code IS NULL")
    op.alter_column("users", "phone_region_code", existing_type=sa.String(length=4), nullable=False)
    op.alter_column("users", "phone_country_code", existing_type=sa.String(length=4), nullable=False)
    op.alter_column("users", "phone_number_e164", existing_type=sa.String(length=20), nullable=False)
