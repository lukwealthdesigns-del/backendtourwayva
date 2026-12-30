"""Item categories, traveller details and custom trip sections."""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0043_planning_extras"
down_revision = "0042_trip_checklists"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("trip_items", sa.Column("category", sa.String(20), nullable=True))
    op.add_column("trips", sa.Column("details", sa.JSON(), nullable=True))
    op.create_table(
        "trip_sections",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("trip_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("trips.id", ondelete="CASCADE"), nullable=False),
        sa.Column("title", sa.String(120), nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("location_name", sa.String(255), nullable=True),
        sa.Column("image_url", sa.String(500), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_trip_sections_trip_id", "trip_sections", ["trip_id"])


def downgrade() -> None:
    op.drop_table("trip_sections")
    op.drop_column("trips", "details")
    op.drop_column("trip_items", "category")
