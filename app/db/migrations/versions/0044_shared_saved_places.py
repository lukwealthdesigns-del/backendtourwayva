"""Saved places that a trip's members can all see."""
import sqlalchemy as sa
from alembic import op

revision = "0044_shared_saved_places"
down_revision = "0043_planning_extras"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("saved_places", sa.Column("shared_with_trip", sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade() -> None:
    op.drop_column("saved_places", "shared_with_trip")
