"""Sent trip alerts, quiet hours and marketing consent."""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0047_trip_alerts"
down_revision = "0046_marketplace_payments"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("notification_preferences", sa.Column("quiet_start", sa.Integer(), nullable=True))
    op.add_column("notification_preferences", sa.Column("quiet_end", sa.Integer(), nullable=True))
    op.add_column("notification_preferences", sa.Column("timezone", sa.String(64), nullable=True))
    op.add_column("notification_preferences", sa.Column("marketing_consent", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.create_table(
        "trip_alerts",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("trip_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("trips.id", ondelete="CASCADE"), nullable=False),
        sa.Column("key", sa.String(120), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("trip_id", "key", name="uq_trip_alert_key"),
    )
    op.create_index("ix_trip_alerts_trip_id", "trip_alerts", ["trip_id"])


def downgrade() -> None:
    op.drop_table("trip_alerts")
    for column in ("marketing_consent", "timezone", "quiet_end", "quiet_start"):
        op.drop_column("notification_preferences", column)
