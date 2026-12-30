"""Make row-level security apply to the table owner too (the role the app connects as).

Harmless while RLS_ENFORCE is off: every policy lets rows through when no user is set.
Note: Postgres superusers and roles with BYPASSRLS ignore row security altogether, so the
application must connect with an ordinary role for this to protect anything.
"""
from alembic import op

revision = "0041_force_row_security"
down_revision = "0040_two_factor"
branch_labels = None
depends_on = None

TABLES = ["user_memories", "conversations", "notifications", "user_sessions", "user_preferences", "attachments",
          "discovery_searches", "trip_days", "trip_versions", "trip_notes", "trip_costs", "trip_routes",
          "trip_preferences", "trips", "trip_items", "messages", "discovery_results"]


def upgrade() -> None:
    for table in TABLES:
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")


def downgrade() -> None:
    for table in TABLES:
        op.execute(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY")
