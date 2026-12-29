"""Group expenses: who paid and who shares each trip cost."""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0039_expense_splitting"
down_revision = "bfbcf9e3b934"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("trip_costs", sa.Column("paid_by", postgresql.UUID(as_uuid=True), nullable=True))
    op.add_column("trip_costs", sa.Column("split_between", postgresql.JSONB(), nullable=True))
    op.create_foreign_key("fk_trip_costs_paid_by_users", "trip_costs", "users", ["paid_by"], ["id"], ondelete="SET NULL")


def downgrade() -> None:
    op.drop_constraint("fk_trip_costs_paid_by_users", "trip_costs", type_="foreignkey")
    op.drop_column("trip_costs", "split_between")
    op.drop_column("trip_costs", "paid_by")
