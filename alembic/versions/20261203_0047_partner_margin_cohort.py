"""Grandfather existing partners; persist the minimum margin at new registration."""

import sqlalchemy as sa

from alembic import op
from app.infrastructure.config import get_settings

revision = "20261203_0047"
down_revision = "20261201_0046"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "partners",
        sa.Column("minimum_gross_margin", sa.Numeric(5, 4), nullable=False, server_default="0"),
    )
    op.create_check_constraint(
        "partner_margin_range", "partners", "minimum_gross_margin >= 0 AND minimum_gross_margin < 1",
    )
    op.add_column("partner_prices", sa.Column("new_partner_price_rub", sa.Numeric(18, 2)))
    # One-time price publication, not a live FX-linked formula.
    settings = get_settings()
    bind = op.get_bind()
    policy = bind.execute(sa.text(
        "SELECT automatic_enabled, rate FROM fx_fallback_settings ORDER BY created_at DESC, id DESC LIMIT 1"
    )).first()
    automatic = bind.execute(sa.text(
        "SELECT rate FROM fx_rate_snapshots ORDER BY created_at DESC, id DESC LIMIT 1"
    )).scalar_one_or_none()
    fallback = policy.rate if policy is not None else settings.rub_per_usdt
    fx = automatic if automatic is not None and (policy is None or policy.automatic_enabled) else fallback
    if fx is None or fx <= 0:
        raise ValueError("valid publication FX required")
    if settings.internal_min_rub_per_usdt is not None:
        fx = max(fx, settings.internal_min_rub_per_usdt)
    bind.execute(sa.text(
        "UPDATE partner_prices SET new_partner_price_rub = "
        "GREATEST(price_rub, CEIL(provider_cost_usdt * :fx / (1 - :margin) * 100) / 100)"
    ), {"fx": fx, "margin": settings.new_partner_min_gross_margin})


def downgrade() -> None:
    op.drop_column("partner_prices", "new_partner_price_rub")
    op.drop_constraint("partner_margin_range", "partners", type_="check")
    op.drop_column("partners", "minimum_gross_margin")
