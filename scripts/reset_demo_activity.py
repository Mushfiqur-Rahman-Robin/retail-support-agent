"""Reset local demo activity tables without touching seed orders or policies.

This is an operator helper for a polluted local development database. It
clears runtime conversation, decision, action, audit and ingestion history so
the local UI starts from a clean state, while preserving tenants, orders,
policy versions and the configured staff identities. It refuses to run in
production and requires the explicit ``--yes`` flag.

Usage from the repository root:

    python -m scripts.reset_demo_activity --yes
"""

import argparse
import asyncio
import sys
from typing import cast

import redis as redis_sync
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from src.config import Settings, get_settings
from src.config.enums import Environment
from src.infrastructure.database import build_database_url
from src.observability import get_logger
from src.staff.provisioning import sync_staff_users

logger = get_logger(__name__)

ACTIVITY_TABLES: tuple[str, ...] = (
    "approvals",
    "provider_calls",
    "action_requests",
    "handovers",
    "kpi_messages",
    "llm_usage",
    "decisions",
    "events",
    "conversations",
    "outbox",
    "media_uploads",
    "audit_events",
    "ingestion_runs",
)
"""Runtime tables owned by demo traffic and test fixtures."""

REDIS_KEY_PATTERNS: tuple[str, ...] = (
    "rate:*",
    "dedup:*",
    "cache:*",
    "login_rate:*",
    "staff_revoked:*",
)

LOCAL_DATABASE_HOSTS: frozenset[str] = frozenset(
    {"localhost", "127.0.0.1", "::1", "postgres", "rsa_db"}
)
"""Hosts accepted as a local development database target."""


def validate_reset_target(settings: Settings) -> None:
    """Refuse anything except a local development environment."""
    if settings.environment is not Environment.DEV:
        raise RuntimeError(
            "reset_demo_activity only runs with ENVIRONMENT=dev, "
            f"got {settings.environment.value!r}"
        )
    if settings.postgres_host.strip().lower() not in LOCAL_DATABASE_HOSTS:
        raise RuntimeError(
            "reset_demo_activity only targets a local database host, "
            f"got {settings.postgres_host!r}"
        )


async def _table_counts(engine: AsyncEngine) -> dict[str, int]:
    counts: dict[str, int] = {}
    async with engine.connect() as connection:
        for table in ACTIVITY_TABLES:
            # The table name comes from the fixed ACTIVITY_TABLES allowlist.
            value = await connection.scalar(
                text(f"SELECT count(*) FROM {table}")  # noqa: S608  # nosec B608
            )
            counts[table] = int(value or 0)
    return counts


async def _clear_activity(engine: AsyncEngine, settings: Settings) -> dict[str, int]:
    before = await _table_counts(engine)
    async with engine.begin() as connection:
        is_superuser = await connection.scalar(text("SHOW is_superuser"))
        if str(is_superuser).lower() != "on":
            raise RuntimeError(
                "reset_demo_activity needs a local Postgres superuser role to "
                "disable the append-only audit trigger during this reset"
            )
        await connection.execute(text("SET LOCAL session_replication_role = 'replica'"))
        for table in ACTIVITY_TABLES:
            # The table name comes from the fixed ACTIVITY_TABLES allowlist.
            await connection.execute(text(f"DELETE FROM {table}"))  # noqa: S608  # nosec B608
        await connection.execute(text("DELETE FROM staff_users"))
    await sync_staff_users(engine, settings)
    return before


def _clear_redis(redis_url: str) -> int:
    if not redis_url:
        return 0
    client = redis_sync.Redis.from_url(
        redis_url, socket_timeout=2, socket_connect_timeout=2
    )
    deleted = 0
    try:
        for pattern in REDIS_KEY_PATTERNS:
            keys = list(client.scan_iter(match=pattern))
            if keys:
                deleted += int(client.delete(*keys))
    except Exception as error:  # noqa: BLE001 - local cleanup is best effort
        logger.warning(
            "demo.reset.redis_skipped",
            error_type=type(error).__name__,
        )
    finally:
        client.close()
    return deleted


async def reset_demo_activity(settings: Settings | None = None) -> dict[str, int]:
    """Delete runtime activity rows and Redis hot state for local demos."""
    resolved_settings = settings if settings is not None else get_settings()
    validate_reset_target(resolved_settings)
    engine = create_async_engine(build_database_url(resolved_settings))
    try:
        counts = await _clear_activity(engine, resolved_settings)
    finally:
        await engine.dispose()
    deleted_keys = _clear_redis(resolved_settings.redis_url)
    logger.info(
        "demo.reset.complete",
        tables=cast(dict[str, object], counts),
        redis_keys=deleted_keys,
    )
    return counts


def main() -> None:
    """Parse the explicit safety flag and run the local reset."""
    parser = argparse.ArgumentParser(
        description="Clear local demo activity while preserving seed orders and policies."
    )
    parser.add_argument(
        "--yes",
        action="store_true",
        help="Required confirmation flag for this destructive local cleanup.",
    )
    args = parser.parse_args()
    if not args.yes:
        raise SystemExit(
            "Refusing to delete local demo activity without --yes. "
            "This command never runs in production."
        )
    counts = asyncio.run(reset_demo_activity())
    for table, count in counts.items():
        sys.stdout.write(f"[reset-demo] {table}: removed {count} row(s)\n")
    sys.stdout.write(
        "[reset-demo] done. Restart the app or run ingestion to recreate a seed run.\n"
    )


if __name__ == "__main__":
    main()
