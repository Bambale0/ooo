"""Grandfather existing partners; persist the minimum margin at new registration."""

import sqlalchemy as sa

from alembic import op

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


def downgrade() -> None:
    op.drop_constraint("partner_margin_range", "partners", type_="check")
    op.drop_column("partners", "minimum_gross_margin")
