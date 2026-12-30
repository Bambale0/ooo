"""Index all arms of the tenant-scoped client request receipt lookup."""

import sqlalchemy as sa

from alembic import op

revision = "20261230_receipt_lookup_indexes"
down_revision = "20261225_director"
branch_labels = None
depends_on = None

_CLIENT = "ix_generations_partner_client_request"
_PREFIX = "ix_generations_partner_idem_pattern"


def upgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        # Recovery traffic must not block ordinary inserts. Production may
        # already have these exact indexes from emergency mitigation.
        with op.get_context().autocommit_block():
            op.execute(
                "CREATE INDEX CONCURRENTLY IF NOT EXISTS " + _CLIENT
                + " ON public.generations (partner_id, (request_payload ->> 'client_request_id'))"
            )
            op.execute(
                "CREATE INDEX CONCURRENTLY IF NOT EXISTS " + _PREFIX
                + " ON public.generations (partner_id, idempotency_key varchar_pattern_ops)"
            )
            if not op.get_context().as_sql:
                # IF NOT EXISTS alone would also accept an invalid concurrent build.
                valid = op.get_bind().execute(sa.text(
                    "SELECT count(*) FROM pg_index i JOIN pg_class c ON c.oid = i.indexrelid "
                    "WHERE i.indrelid = 'public.generations'::regclass "
                    "AND c.relname IN (:client, :prefix) AND i.indisvalid AND i.indisready"
                ), {"client": _CLIENT, "prefix": _PREFIX}).scalar_one()
                if valid != 2:
                    raise RuntimeError("Client receipt index build is not valid; inspect before retrying migration")
    else:
        op.create_index(_CLIENT, "generations", ["partner_id", sa.text("(request_payload ->> 'client_request_id')")])
        op.create_index(_PREFIX, "generations", ["partner_id", "idempotency_key"])


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        with op.get_context().autocommit_block():
            op.execute("DROP INDEX CONCURRENTLY IF EXISTS public." + _PREFIX)
            op.execute("DROP INDEX CONCURRENTLY IF EXISTS public." + _CLIENT)
    else:
        op.drop_index(_PREFIX, table_name="generations")
        op.drop_index(_CLIENT, table_name="generations")
