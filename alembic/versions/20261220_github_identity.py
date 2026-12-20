"""Permit verified GitHub identities and independent GitHub registration."""

import sqlalchemy as sa

from alembic import op

revision = "20261220_github_identity"
down_revision = "20261220_web_referral_identity"
branch_labels = None
depends_on = None

_APPLICATIONS = "partner_applications"
_IDENTITIES = "partner_identities"
_APPLICATION_CHECK = "application_login_identity"
_PROVIDER_CHECK = "partner_identity_provider"
_UNIQUE = "uq_partner_applications_github_subject"


def upgrade() -> None:
    op.add_column(_APPLICATIONS, sa.Column("github_subject", sa.String(128), nullable=True))
    op.create_unique_constraint(_UNIQUE, _APPLICATIONS, ["github_subject"])
    op.drop_constraint(_APPLICATION_CHECK, _APPLICATIONS, type_="check")
    op.create_check_constraint(
        _APPLICATION_CHECK, _APPLICATIONS,
        "((telegram_id IS NOT NULL) AND yandex_subject IS NULL AND github_subject IS NULL) OR "
        "((yandex_subject IS NOT NULL) AND telegram_id IS NULL AND github_subject IS NULL) OR "
        "((github_subject IS NOT NULL) AND telegram_id IS NULL AND yandex_subject IS NULL)",
    )
    op.drop_constraint(_PROVIDER_CHECK, _IDENTITIES, type_="check")
    op.create_check_constraint(_PROVIDER_CHECK, _IDENTITIES, "provider IN ('yandex', 'github')")


def downgrade() -> None:
    for statement in (
        "SELECT EXISTS (SELECT 1 FROM partner_applications WHERE github_subject IS NOT NULL)",
        "SELECT EXISTS (SELECT 1 FROM partner_identities WHERE provider = 'github')",
    ):
        if op.get_bind().scalar(sa.text(statement)):
            raise RuntimeError("GitHub identities exist; disable the login and roll back application code only")
    op.drop_constraint(_PROVIDER_CHECK, _IDENTITIES, type_="check")
    op.create_check_constraint(_PROVIDER_CHECK, _IDENTITIES, "provider = 'yandex'")
    op.drop_constraint(_APPLICATION_CHECK, _APPLICATIONS, type_="check")
    op.create_check_constraint(
        _APPLICATION_CHECK, _APPLICATIONS, "(telegram_id IS NOT NULL) <> (yandex_subject IS NOT NULL)",
    )
    op.drop_constraint(_UNIQUE, _APPLICATIONS, type_="unique")
    op.drop_column(_APPLICATIONS, "github_subject")
