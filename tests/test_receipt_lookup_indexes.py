
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy.dialects import postgresql
from sqlalchemy.schema import CreateIndex

from app.generations.models import Generation


def test_receipt_lookup_model_indexes_cover_prefix_and_json_expression():
    indexes = {index.name: index for index in Generation.__table__.indexes}
    client = str(CreateIndex(indexes["ix_generations_partner_client_request"]).compile(dialect=postgresql.dialect()))
    prefix = str(CreateIndex(indexes["ix_generations_partner_idem_pattern"]).compile(dialect=postgresql.dialect()))
    assert "(partner_id, (request_payload ->> 'client_request_id'))" in client
    assert "(partner_id, idempotency_key varchar_pattern_ops)" in prefix
    assert not indexes["ix_generations_partner_client_request"].unique
    assert not indexes["ix_generations_partner_idem_pattern"].unique


def test_receipt_index_migration_is_additive_and_reversible_on_sqlite():
    from importlib.util import module_from_spec, spec_from_file_location
    from pathlib import Path

    spec = spec_from_file_location(
        "receipt_index_revision", Path("alembic/versions/20261230_receipt_lookup_indexes.py")
    )
    assert spec and spec.loader
    revision = module_from_spec(spec)
    spec.loader.exec_module(revision)
    with sa.create_engine("sqlite://").begin() as connection:
        connection.exec_driver_sql(
            "CREATE TABLE generations (partner_id TEXT, idempotency_key TEXT, request_payload JSON)"
        )
        rows = [("p1", "k1", '{"client_request_id":"same"}'), ("p2", "k1", '{"client_request_id":"same"}')]
        connection.exec_driver_sql("INSERT INTO generations VALUES (?, ?, ?)", rows)
        context = MigrationContext.configure(connection)
        with Operations.context(context):
            revision.upgrade()
            names = set(connection.exec_driver_sql("SELECT name FROM sqlite_master WHERE type='index'").scalars())
            assert {"ix_generations_partner_client_request", "ix_generations_partner_idem_pattern"} <= names
            revision.downgrade()
        assert connection.exec_driver_sql("SELECT * FROM generations ORDER BY partner_id").all() == rows
        assert not connection.exec_driver_sql("SELECT name FROM sqlite_master WHERE type='index'").all()
