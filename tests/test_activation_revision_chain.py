"""Both activation slices must upgrade from the deployed locale revision."""

from alembic.config import Config
from alembic.script import ScriptDirectory


def test_activation_revisions_are_linear_from_telegram_locale():
    scripts = ScriptDirectory.from_config(Config("alembic.ini"))
    assert len(scripts.get_heads()) == 1
    activation = scripts.get_revision("20261221_partner_onboarding")
    assert activation.down_revision == "20261220_acquisition_first_touch"
    assert scripts.get_revision(activation.down_revision).down_revision == "20261220_telegram_locale"
