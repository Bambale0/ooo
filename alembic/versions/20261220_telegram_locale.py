"""Persist the last observed Telegram cabinet language."""

import sqlalchemy as sa

from alembic import op

revision = "20261220_telegram_locale"
down_revision = "20261220_github_identity"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("bot_dialogs", sa.Column("telegram_locale", sa.String(2), nullable=True))


def downgrade() -> None:
    op.drop_column("bot_dialogs", "telegram_locale")
