"""Composite indexes for the hottest list queries (chat history, conversation list, notifications, trip list).

Revision ID: 0037_performance_indexes
Revises: 0036_optional_phone
Create Date: 2026-12-12

Each one matches a query that filters on one column and sorts on another, so PostgreSQL can read the rows already in order instead of sorting
them. ``if_not_exists`` keeps the migration safe to re-run.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0037_performance_indexes"
down_revision: Union[str, None] = "0036_optional_phone"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_index("ix_messages_conversation_created", "messages", ["conversation_id", "created_at"], if_not_exists=True)
    op.create_index("ix_conversations_user_updated", "conversations", ["user_id", sa.text("updated_at DESC")], if_not_exists=True)
    op.create_index("ix_notifications_user_created", "notifications", ["user_id", sa.text("created_at DESC")], if_not_exists=True)
    op.create_index("ix_notifications_user_unread", "notifications", ["user_id"], postgresql_where=sa.text("read_at IS NULL"), if_not_exists=True)
    op.create_index("ix_trips_owner_created", "trips", ["owner_id", sa.text("created_at DESC")], if_not_exists=True)


def downgrade() -> None:
    for name, table in (("ix_trips_owner_created", "trips"), ("ix_notifications_user_unread", "notifications"), ("ix_notifications_user_created", "notifications"),
                        ("ix_conversations_user_updated", "conversations"), ("ix_messages_conversation_created", "messages")):
        op.drop_index(name, table_name=table, if_exists=True)
