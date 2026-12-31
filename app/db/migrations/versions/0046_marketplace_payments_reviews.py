"""Booking payments, verified reviews and free-cancellation terms."""
import sqlalchemy as sa
from alembic import op

from app.db.models.business import BookingPayment, Review

revision = "0046_marketplace_payments"
down_revision = "0045_business_and_bookings"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 0045 creates its tables from the current models, so on a fresh database this column already exists.
    columns = {c["name"] for c in sa.inspect(op.get_bind()).get_columns("listings")}
    if "free_cancel_days" not in columns:
        op.add_column("listings", sa.Column("free_cancel_days", sa.Integer(), nullable=True))
    op.alter_column("ledger_entries", "kind", type_=sa.String(32), existing_type=sa.String(24), existing_nullable=False)
    for model in (BookingPayment, Review):
        model.__table__.create(op.get_bind(), checkfirst=False)


def downgrade() -> None:
    for model in (Review, BookingPayment):
        model.__table__.drop(op.get_bind(), checkfirst=False)
    op.drop_column("listings", "free_cancel_days")
