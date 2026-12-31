"""Terminals and timetabled departures."""
from alembic import op

from app.db.models.transport import Departure, Terminal

revision = "0048_transport"
down_revision = "0047_trip_alerts"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for model in (Terminal, Departure):
        model.__table__.create(op.get_bind(), checkfirst=False)


def downgrade() -> None:
    for model in (Departure, Terminal):
        model.__table__.drop(op.get_bind(), checkfirst=False)
