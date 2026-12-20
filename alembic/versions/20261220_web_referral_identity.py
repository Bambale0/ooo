"""Allow a canonical Partner to hold a referral decision without Telegram."""

import sqlalchemy as sa

from alembic import op

revision = "20261220_web_referral_identity"
down_revision = "20261212_broadcast_popup"
branch_labels = None
depends_on = None

_CHECK = "referral_attribution_has_identity"
_TABLE = "referral_attributions"
_LEDGER = "referral_commissions"
_LEDGER_CHECK = "referral_commission_has_identity"
_LEDGER_FK = "fk_referral_commissions_referred_partner_id_partners"
_LEDGER_IDX = "ix_referral_commissions_referred_partner_id"


def upgrade() -> None:
    op.create_table(
        "web_referral_switch",
        sa.Column("id", sa.Integer(), autoincrement=False, primary_key=True),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("updated_by", sa.String(36), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("id = 1", name="web_referral_switch_singleton"),
    )
    op.create_check_constraint(
        _CHECK, _TABLE, "referred_partner_id IS NOT NULL OR referred_telegram_id IS NOT NULL",
    )
    op.alter_column(_TABLE, "referred_telegram_id", existing_type=sa.String(64), nullable=True)
    op.add_column(_LEDGER, sa.Column("referred_partner_id", sa.String(36), nullable=True))
    op.create_foreign_key(_LEDGER_FK, _LEDGER, "partners", ["referred_partner_id"], ["id"])
    op.create_index(_LEDGER_IDX, _LEDGER, ["referred_partner_id"])
    op.create_check_constraint(
        _LEDGER_CHECK, _LEDGER, "referred_partner_id IS NOT NULL OR referred_telegram_id IS NOT NULL",
    )
    op.alter_column(_LEDGER, "referred_telegram_id", existing_type=sa.String(64), nullable=True)


def downgrade() -> None:
    # Roll back the feature in configuration first; a schema downgrade cannot
    # discard the existing decisions made for web-only partners.
    for table in (_TABLE, _LEDGER):
        if op.get_bind().execute(sa.text(
            f"SELECT 1 FROM {table} WHERE referred_telegram_id IS NULL LIMIT 1"
        )).scalar() is not None:
            raise RuntimeError("Cannot downgrade with existing web referral records")
    op.alter_column(_LEDGER, "referred_telegram_id", existing_type=sa.String(64), nullable=False)
    op.drop_constraint(_LEDGER_CHECK, _LEDGER, type_="check")
    op.drop_index(_LEDGER_IDX, table_name=_LEDGER)
    op.drop_constraint(_LEDGER_FK, _LEDGER, type_="foreignkey")
    op.drop_column(_LEDGER, "referred_partner_id")
    op.alter_column(_TABLE, "referred_telegram_id", existing_type=sa.String(64), nullable=False)
    op.drop_constraint(_CHECK, _TABLE, type_="check")
    op.drop_table("web_referral_switch")
