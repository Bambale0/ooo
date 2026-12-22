"""Both activation slices must upgrade from the deployed locale revision."""

import pytest
import sqlalchemy as sa
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory


def test_activation_revisions_are_linear_from_telegram_locale():
    scripts = ScriptDirectory.from_config(Config("alembic.ini"))
    assert len(scripts.get_heads()) == 1
    activation = scripts.get_revision("20261221_partner_onboarding")
    assert activation.down_revision == "20261220_acquisition_first_touch"
    assert scripts.get_revision(activation.down_revision).down_revision == "20261220_telegram_locale"


def test_activation_downgrade_preserves_nonempty_tables_and_existing_partner():
    scripts = ScriptDirectory.from_config(Config("alembic.ini"))
    attribution = scripts.get_revision("20261220_acquisition_first_touch").module
    onboarding = scripts.get_revision("20261221_partner_onboarding").module
    with sa.create_engine("sqlite://").begin() as conn:
        conn.exec_driver_sql("PRAGMA foreign_keys=ON")
        conn.exec_driver_sql("CREATE TABLE partners (id VARCHAR(36) PRIMARY KEY, balance INTEGER NOT NULL)")
        conn.exec_driver_sql("INSERT INTO partners VALUES ('owner', 12345)")
        with Operations.context(MigrationContext.configure(conn)):
            attribution.upgrade()
            onboarding.upgrade()
            conn.exec_driver_sql(
                "INSERT INTO partner_acquisitions (partner_id, source, channel, policy, captured_at) "
                "VALUES ('owner','demo','web','test',CURRENT_TIMESTAMP)"
            )
            conn.exec_driver_sql(
                "INSERT INTO partner_onboarding_progress (partner_id, definition_version, revision, status) "
                "VALUES ('owner',1,1,'skipped')"
            )
            with pytest.raises(RuntimeError, match="Retain onboarding choices"):
                onboarding.downgrade()
            assert conn.scalar(sa.text("SELECT status FROM partner_onboarding_progress")) == "skipped"
            conn.exec_driver_sql("DELETE FROM partner_onboarding_progress")
            onboarding.downgrade()
            with pytest.raises(RuntimeError, match="Retain existing acquisition snapshots"):
                attribution.downgrade()
            assert conn.scalar(sa.text("SELECT source FROM partner_acquisitions")) == "demo"
            conn.exec_driver_sql("DELETE FROM partner_acquisitions")
            attribution.downgrade()
        assert sa.inspect(conn).get_table_names() == ["partners"]
        assert conn.scalar(sa.text("SELECT balance FROM partners WHERE id='owner'")) == 12345
