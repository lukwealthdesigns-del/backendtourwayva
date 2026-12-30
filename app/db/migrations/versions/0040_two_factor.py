"""Two-factor sign-in columns."""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0040_two_factor"
down_revision = "0039_expense_splitting"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("totp_secret", sa.String(255), nullable=True))
    op.add_column("users", sa.Column("totp_enabled_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("users", sa.Column("totp_last_step", sa.BigInteger(), nullable=True))
    op.add_column("users", sa.Column("totp_recovery_codes", postgresql.JSONB(), nullable=True))


def downgrade() -> None:
    for column in ("totp_recovery_codes", "totp_last_step", "totp_enabled_at", "totp_secret"):
        op.drop_column("users", column)
