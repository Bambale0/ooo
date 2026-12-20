"""Add optional immutable consented first-touch campaign snapshots."""
import sqlalchemy as sa

from alembic import op

revision = "20261220_acquisition_first_touch"
down_revision = "20261220_github_identity"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "partner_acquisitions",
        sa.Column("partner_id", sa.String(36), sa.ForeignKey("partners.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("source", sa.String(64), nullable=False),
        sa.Column("medium", sa.String(64)),
        sa.Column("campaign", sa.String(64)),
        sa.Column("channel", sa.String(12), nullable=False),
        sa.Column("policy", sa.String(32), nullable=False),
        sa.Column("captured_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    if op.get_bind().scalar(sa.text("SELECT EXISTS (SELECT 1 FROM partner_acquisitions)")):
        raise RuntimeError("Retain existing acquisition snapshots; disable configuration instead")
    op.drop_table("partner_acquisitions")
