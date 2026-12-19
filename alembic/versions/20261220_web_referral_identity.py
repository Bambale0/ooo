"""Allow a canonical Partner to hold a referral decision without Telegram."""

import sqlalchemy as sa

from alembic import op

revision = "20261220_web_referral_identity"
down_revision = "20261212_broadcast_popup"
branch_labels = None
depends_on = None

_CHECK = "referral_attribution_has_identity"
_TABLE = "referral_attributions"


def upgrade() -> None:
    op.create_check_constraint(
        _CHECK, _TABLE, "referred_partner_id IS NOT NULL OR referred_telegram_id IS NOT NULL",
    )
    op.alter_column(_TABLE, "referred_telegram_id", existing_type=sa.String(64), nullable=True)


def downgrade() -> None:
    # Roll back the feature in configuration first; a schema downgrade cannot
    # discard the existing decisions made for web-only partners.
    if op.get_bind().execute(sa.text(
        "SELECT 1 FROM referral_attributions WHERE referred_telegram_id IS NULL LIMIT 1"
    )).scalar() is not None:
        raise RuntimeError("Cannot downgrade with existing web referral decisions")
    op.alter_column(_TABLE, "referred_telegram_id", existing_type=sa.String(64), nullable=False)
    op.drop_constraint(_CHECK, _TABLE, type_="check")
