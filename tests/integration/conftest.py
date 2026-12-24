"""Shared fixtures for integration tests (ED-28, t-v1-data-layer).

Integration tests run against the dockerized Postgres and Redis from
docker-compose.dev.yml (host ports 5434 and 6381 per ED-37, or whatever the
ambient environment provides, which is how CI and the compose app service
reach their own database). Credentials fall back to the committed compose dev
defaults; no real secret is ever involved. The session fixture applies
migrations once, so the suite is self-sufficient after the stack is up.
"""

import os
from collections.abc import AsyncGenerator
from pathlib import Path

import asyncpg
import pytest
import pytest_asyncio
from alembic import command
from alembic.config import Config
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncConnection, create_async_engine

from src.config import get_settings
from src.infrastructure.database import build_database_url

COMPOSE_DEV_DEFAULTS: dict[str, str] = {
    "POSTGRES_USER": "rsa",
    "POSTGRES_PASSWORD": "rsa_dev_password",
    "POSTGRES_DB": "retail_support",
    "POSTGRES_HOST": "localhost",
    "POSTGRES_PORT": "5434",
    "REDIS_URL": "redis://localhost:6381/0",
    # Placeholder LLM and staff settings so Settings constructs anywhere the
    # committed defaults are valid. Values are inert fakes: no real secret is
    # involved (the same placeholders CI exports).
    "DEFAULT_LLM_PROVIDER": "openrouter",
    "OPENROUTER_API_KEY": "integration-placeholder-key",
    "OPENROUTER_MODEL": "google/gemini-2.5-flash-lite",
    "GEMINI_API_KEY": "integration-placeholder-key",
    "GEMINI_MODEL": "gemini-2.5-flash-lite",
    "STAFF_SESSION_SECRET": "integration-placeholder-signing-secret",
}


@pytest.fixture(scope="session", autouse=True)
def applied_schema() -> None:
    """Apply migrations once per session, honestly skipped without the stack."""
    for key, value in COMPOSE_DEV_DEFAULTS.items():
        os.environ.setdefault(key, value)
    get_settings.cache_clear()
    repository_root = Path(__file__).resolve().parents[2]
    alembic_config = Config(str(repository_root / "alembic.ini"))
    alembic_config.set_main_option(
        "script_location", str(repository_root / "src" / "alembic")
    )
    try:
        command.upgrade(alembic_config, "head")
    except (ConnectionError, OSError, asyncpg.PostgresError, OperationalError) as error:
        pytest.skip(
            f"dev database unreachable, start the stack first "
            f"(docker compose -f docker-compose.dev.yml up -d postgres redis): {error}"
        )


@pytest_asyncio.fixture()
async def database_connection() -> AsyncGenerator[AsyncConnection]:
    """One connection per test, with every test change rolled back."""
    settings = get_settings()
    engine = create_async_engine(build_database_url(settings))
    try:
        async with engine.connect() as connection:
            transaction = await connection.begin()
            try:
                yield connection
            finally:
                await transaction.rollback()
    finally:
        await engine.dispose()
