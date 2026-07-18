# ═══════════════════════════════════════════════════════════════════════════════
# Alembic Migration Template — Telegram AI Bot
# ═══════════════════════════════════════════════════════════════════════════════
#
# Usage:
#   alembic revision -m "create_user_conversations_table"
#
# Naming convention: <verb>_<entity>_<detail>
#   Examples: create_users_table, add_conversations_fk, drop_legacy_logs
#
# Every migration MUST have a reversible downgrade.
# Run `alembic downgrade -1` to verify rollback before merging.
# ═══════════════════════════════════════════════════════════════════════════════

"""create user conversations table

Revision ID: a1b2c3d4e5f6
Revises: prev_revision_id
Create Date: 2025-01-15 10:30:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# ── Revision identifiers ───────────────────────────────────────────────────────
# revision stores THIS migration's unique ID.
# down_revision stores the PARENT migration's ID (None for the first migration).
revision: str = "a1b2c3d4e5f6"
down_revision: str | None = "prev_revision_id"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


# ── Upgrade: apply schema changes ─────────────────────────────────────────────
def upgrade() -> None:
    op.create_table(
        "user_conversations",
        sa.Column("id", sa.BigInteger(), autoincrement=True, primary_key=True),
        sa.Column("telegram_user_id", sa.BigInteger(), nullable=False),
        sa.Column("thread_id", sa.String(64), nullable=False),
        # Store serialized message history as JSON text for flexibility.
        sa.Column("context_json", sa.Text(), nullable=True),
        sa.Column("llm_provider", sa.String(32), nullable=False, server_default="openai"),
        sa.Column("token_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(),
                   onupdate=sa.func.now()),
    )

    # Index for the primary lookup pattern: all conversations by a Telegram user.
    op.create_index(
        "ix_user_conversations_tg_user",
        "user_conversations",
        ["telegram_user_id"],
    )
    # Composite index for efficient thread retrieval within a user scope.
    op.create_index(
        "ix_user_conversations_tg_user_thread",
        "user_conversations",
        ["telegram_user_id", "thread_id"],
        unique=True,
    )
    # Index for GC queries: find stale conversations by age.
    op.create_index(
        "ix_user_conversations_updated",
        "user_conversations",
        ["updated_at"],
    )


# ── Downgrade: revert schema changes ──────────────────────────────────────────
def downgrade() -> None:
    # Drop indexes BEFORE the table to avoid constraint violations.
    op.drop_index("ix_user_conversations_updated", table_name="user_conversations")
    op.drop_index("ix_user_conversations_tg_user_thread", table_name="user_conversations")
    op.drop_index("ix_user_conversations_tg_user", table_name="user_conversations")
    op.drop_table("user_conversations")