"""A switch for the Companion learning from conversations."""
import sqlalchemy as sa
from alembic import op

revision = "0049_companion_learning"
down_revision = "0048_transport"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("companion_learning", sa.Boolean(), nullable=False, server_default=sa.true()))


def downgrade() -> None:
    op.drop_column("users", "companion_learning")
