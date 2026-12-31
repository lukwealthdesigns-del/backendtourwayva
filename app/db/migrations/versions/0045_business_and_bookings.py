"""Supplier businesses, listings, bookings, their history and the commission ledger."""
from alembic import op

from app.db.models.business import Booking, BookingEvent, Business, BusinessMember, LedgerEntry, Listing

revision = "0045_business_and_bookings"
down_revision = "0044_shared_saved_places"
branch_labels = None
depends_on = None

TABLES = [m.__table__ for m in (Business, BusinessMember, Listing, Booking, BookingEvent, LedgerEntry)]


def upgrade() -> None:
    bind = op.get_bind()
    for table in TABLES:
        table.create(bind, checkfirst=False)


def downgrade() -> None:
    bind = op.get_bind()
    for table in reversed(TABLES):
        table.drop(bind, checkfirst=False)
