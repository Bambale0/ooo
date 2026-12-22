import asyncio
from logging.config import fileConfig

from sqlalchemy import pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import async_engine_from_config

from alembic import context
from app.accounts import models as account_models  # noqa: F401
from app.acquisition import models as acquisition_models  # noqa: F401
from app.billing import models as billing_models  # noqa: F401
from app.broadcasts import models as broadcast_models  # noqa: F401
from app.catalog import models as catalog_models  # noqa: F401
from app.generations import models as generation_models  # noqa: F401
from app.infrastructure.config import get_settings
from app.infrastructure.database import Base
from app.media import models as media_models  # noqa: F401
from app.onboarding import models as onboarding_models  # noqa: F401
from app.payments import models as payment_models  # noqa: F401
from app.providers import models as provider_models  # noqa: F401
from app.referrals import models as referral_models  # noqa: F401
from app.support import models as support_models  # noqa: F401
from app.telegram import models as telegram_models  # noqa: F401
from app.webhooks import models as webhook_models  # noqa: F401

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def get_database_url() -> str:
    return get_settings().database_url


def run_migrations_offline() -> None:
    context.configure(
        url=get_database_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection: Connection) -> None:
    context.configure(connection=connection, target_metadata=target_metadata)
    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    configuration = config.get_section(config.config_ini_section, {})
    configuration["sqlalchemy.url"] = get_database_url()
    connectable = async_engine_from_config(
        configuration,
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)

    await connectable.dispose()


def run_migrations_online() -> None:
    asyncio.run(run_async_migrations())


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
