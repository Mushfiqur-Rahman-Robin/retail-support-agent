"""Postgres connectivity seam: URL composition and the app engine (ED-19).

The URL is built from typed settings, never from raw strings or environment
reads (ED-24). The password lives inside a ``sqlalchemy.URL`` object so an
accidental repr or log line never prints it. Strings are rendered only with
``hide_password`` where Alembic's offline mode needs a reviewable script.
"""

from sqlalchemy import URL
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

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
    """Render a URL for review with the password hidden."""
    return url.render_as_string(hide_password=True)


IDLE_IN_TRANSACTION_TIMEOUT_MS: str = "30000"
"""Kill sessions idle inside a transaction after 30 seconds (EC-F-09 class).

An abandoned transaction (a cancelled request, a crashed client) would
otherwise hold row locks forever and stall every later delivery of the same
identity. The timeout is the database level safety net under the code level
transaction discipline.
"""


def build_engine(settings: Settings) -> AsyncEngine:
    """Create the process wide async engine (connection pooling is the engine)."""
    return create_async_engine(
        build_database_url(settings),
        pool_pre_ping=True,
        pool_size=settings.db_pool_size,
        max_overflow=settings.db_max_overflow,
        connect_args={
            "server_settings": {
                "idle_in_transaction_session_timeout": IDLE_IN_TRANSACTION_TIMEOUT_MS
            }
        },
    )
