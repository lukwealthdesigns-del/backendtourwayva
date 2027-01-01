"""Guides with likes, views and reports."""
from alembic import op

from app.db.models.guide import Guide, GuideLike, GuideReport, GuideView

revision = "0050_guides"
down_revision = "0049_companion_learning"
branch_labels = None
depends_on = None

MODELS = (Guide, GuideLike, GuideView, GuideReport)


def upgrade() -> None:
    for model in MODELS:
        model.__table__.create(op.get_bind(), checkfirst=False)


def downgrade() -> None:
    for model in reversed(MODELS):
        model.__table__.drop(op.get_bind(), checkfirst=False)
