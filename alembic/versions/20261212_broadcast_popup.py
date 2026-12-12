"""Opt-in dashboard visibility for recipient-scoped announcements."""

import sqlalchemy as sa

from alembic import op

revision = "20261212_broadcast_popup"
down_revision = "20261203_0047"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "broadcasts", sa.Column("show_on_dashboard", sa.Boolean(), nullable=False, server_default=sa.false())
    )


def downgrade() -> None:
    op.drop_column("broadcasts", "show_on_dashboard")
