"""Timestamp newly observed dialogs and the first successfully handled start."""

import sqlalchemy as sa

from alembic import op

revision = "20261210_0048"
down_revision = "20261203_0047"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Old rows intentionally remain NULL. No guessed historical acquisition dates.
    op.add_column("bot_dialogs", sa.Column("first_seen_at", sa.DateTime(timezone=True)))
    op.add_column("bot_dialogs", sa.Column("first_start_at", sa.DateTime(timezone=True)))
    op.create_index("ix_bot_dialogs_first_start_at", "bot_dialogs", ["first_start_at"])


def downgrade() -> None:
    op.drop_index("ix_bot_dialogs_first_start_at", table_name="bot_dialogs")
    op.drop_column("bot_dialogs", "first_start_at")
    op.drop_column("bot_dialogs", "first_seen_at")
