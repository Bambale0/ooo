"""Add optional canonical Partner onboarding progress (no backfill)."""

import sqlalchemy as sa

from alembic import op

revision = "20261221_partner_onboarding"
down_revision = "20261220_acquisition_first_touch"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "partner_onboarding_progress",
        sa.Column("partner_id", sa.String(36), sa.ForeignKey("partners.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("definition_version", sa.Integer(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("intent", sa.String(24)),
        sa.CheckConstraint("definition_version = 1", name="onboarding_definition_v1"),
        sa.CheckConstraint("revision > 0", name="onboarding_revision_positive"),
        sa.CheckConstraint("status IN ('not_started', 'active', 'skipped')", name="onboarding_status_v1"),
        sa.CheckConstraint(
            "intent IS NULL OR intent IN ('existing_project', 'migration', 'new_service', "
            "'partnership', 'development')",
            name="onboarding_intent_v1",
        ),
        sa.CheckConstraint(
            "(status = 'active' AND intent IS NOT NULL) OR status = 'skipped' "
            "OR (status = 'not_started' AND intent IS NULL)",
            name="onboarding_status_intent_consistent",
        ),
    )


def downgrade() -> None:
    if op.get_bind().scalar(sa.text("SELECT EXISTS (SELECT 1 FROM partner_onboarding_progress)")):
        raise RuntimeError("Retain onboarding choices; disable rollout instead")
    op.drop_table("partner_onboarding_progress")
