"""Postgres connectivity seam: URL composition for the app engine and Alembic (ED-19).

The URL is built from typed settings, never from raw strings or environment
reads (ED-24). The password lives inside a ``sqlalchemy.URL`` object so an
accidental repr or log line never prints it. Strings are rendered only with
``hide_password`` where Alembic's offline mode needs a reviewable script.
"""

from sqlalchemy import URL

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
