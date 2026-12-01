"""Temporary playground reference uploads."""

import sqlalchemy as sa

from alembic import op

revision = "20261201_0046"
down_revision = "20261130_0045"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "playground_uploads",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("partner_id", sa.String(36), sa.ForeignKey("partners.id", ondelete="CASCADE"), nullable=False),
        sa.Column("content", sa.LargeBinary(), nullable=False),
        sa.Column("content_type", sa.String(32), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_playground_uploads_partner_id", "playground_uploads", ["partner_id"])
    op.create_index("ix_playground_uploads_expires_at", "playground_uploads", ["expires_at"])


def downgrade() -> None:
    op.drop_table("playground_uploads")
