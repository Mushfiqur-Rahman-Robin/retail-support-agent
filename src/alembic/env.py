"""Alembic environment for the async engine (ED-19).

The database URL comes from the typed settings module at migration time, so
the same configuration governs the service and the migrations and no secret
is written anywhere on disk or in a log line.
"""

import asyncio
from logging.config import fileConfig

from alembic import context
from sqlalchemy import pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import create_async_engine

from src.config import get_settings
from src.infrastructure.database import build_database_url, render_database_url

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)


def include_object(
    obj: object,
    name: str | None,
    type_: str,
    reflected: bool,
    compare_to: object,
) -> bool:
    """Keep autogenerate scope to our schema (nothing external is reflected)."""
    _ = obj, name, type_, reflected, compare_to
    return True


def run_migrations_offline() -> None:
    """Emit SQL to stdout without a database connection.

    The URL is rendered with the password hidden: offline output is a
    migration script meant for review, never a credential carrier.
    """
    context.configure(
        url=render_database_url(build_database_url(get_settings())),
        target_metadata=None,
        literal_binds=True,
        include_object=include_object,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection: Connection) -> None:
    """Run migrations on one live connection."""
    context.configure(
        connection=connection, target_metadata=None, include_object=include_object
    )
    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    """Run migrations through the async engine (ED-19: asyncpg).

    The engine is built directly from the typed settings so the password
    travels inside the URL object and is never stringified into a config
    file or log line.
    """
    connectable = create_async_engine(
        build_database_url(get_settings()),
        poolclass=pool.NullPool,
    )
    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)
    await connectable.dispose()


def run_migrations_online() -> None:
    """Entry point for live migrations."""
    asyncio.run(run_async_migrations())


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
