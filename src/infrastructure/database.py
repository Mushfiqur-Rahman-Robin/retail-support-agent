"""Postgres connectivity seam: URL composition and async engine factory (ED-19).

The URL is built from typed settings, never from raw strings or environment
reads (ED-24). The password lives inside a ``sqlalchemy.URL`` object so an
accidental repr or log line never prints it; strings are rendered only with
``hide_password`` where Alembic needs a config value.
"""

from collections.abc import AsyncGenerator

from sqlalchemy import URL
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from src.config import Settings

POSTGRES_DRIVER: str = "postgresql+asyncpg"


def build_database_url(settings: Settings) -> URL:
    """Compose the asyncpg database URL from the typed settings."""
    return URL.create(
        drivername=POSTGRES_DRIVER,
        username=settings.postgres_user,
        password=settings.postgres_password.get_secret_value(),
        host=settings.postgres_host,
        port=settings.postgres_port,
        database=settings.postgres_db,
    )


def render_database_url(url: URL) -> str:
    """Render a URL for Alembic configuration with the password hidden."""
    return url.render_as_string(hide_password=True)


def build_engine(settings: Settings) -> AsyncEngine:
    """Create the process wide async engine (connection pooling is the engine)."""
    return create_async_engine(
        build_database_url(settings),
        pool_pre_ping=True,
    )


def build_session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    """Create the session factory used by repositories and workers."""
    return async_sessionmaker(engine, expire_on_commit=False)


async def provide_session(
    session_factory: async_sessionmaker[AsyncSession],
) -> AsyncGenerator[AsyncSession]:
    """Yield one session per unit of work, closing it deterministically."""
    async with session_factory() as session:
        yield session
