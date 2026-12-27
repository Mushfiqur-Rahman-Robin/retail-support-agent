"""Shared fixtures for integration tests (ED-28, t-v1-data-layer).

Integration tests run against the dockerized Postgres and Redis from
docker-compose.dev.yml (host ports 5434 and 6381 per ED-37, or whatever the
ambient environment provides, which is how CI and the compose app service
reach their own database). Credentials fall back to the committed compose dev
defaults; no real secret is ever involved. The session fixture applies
migrations once, so the suite is self-sufficient after the stack is up.
"""

import asyncio
import os
from collections.abc import AsyncGenerator, Iterator
from pathlib import Path
from typing import Any, TypeVar

import asyncpg
import pytest
import pytest_asyncio
from alembic import command
from alembic.config import Config
from pydantic import BaseModel
from sqlalchemy import bindparam, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncConnection, create_async_engine

from src.config import Settings, get_settings
from src.domain.ports import ChatMessage, CompletionResult
from src.infrastructure.database import build_database_url

OutputModelT = TypeVar("OutputModelT", bound=BaseModel)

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
    "OPENROUTER_FALLBACK_API_KEY": "integration-placeholder-key",
    "OPENROUTER_MODEL": "google/gemini-2.5-flash-lite",
    "GEMINI_API_KEY": "integration-placeholder-key",
    "GEMINI_MODEL": "gemini-3.1-flash-lite",
    "STAFF_SESSION_SECRET": "integration-placeholder-signing-secret",
    "WORKER_ENABLED": "false",
    "SITE_ACCESS_USERNAME": "",
    "SITE_ACCESS_PASSWORD": "",
}


@pytest.fixture(autouse=True)
def clean_redis_test_state() -> None:
    """Clear shared Redis hot state before each integration test.

    The rate limiter, dedup marker, semantic cache and login limiter live in
    Redis by design. Clearing their keys per test keeps tests isolated and
    rerun safe without weakening the production behavior.
    """
    import redis as redis_sync

    redis_url = os.environ.get("REDIS_URL", "redis://localhost:6381/0")
    try:
        client = redis_sync.Redis.from_url(
            redis_url, socket_timeout=1, socket_connect_timeout=1
        )
        try:
            for pattern in (
                "rate:*",
                "dedup:*",
                "cache:*",
                "login_rate:*",
                "staff_revoked:*",
            ):
                keys = list(client.scan_iter(match=pattern))
                if keys:
                    client.delete(*keys)
        finally:
            client.close()
    except Exception:  # noqa: BLE001 - Redis optional in minimal environments
        return


SERIAL_ACTIVITY_TABLES: tuple[str, ...] = (
    "approvals",
    "provider_calls",
    "llm_usage",
    "audit_events",
    "kpi_messages",
    "handovers",
    "decisions",
    "events",
    "outbox",
    "ingestion_runs",
    "policy_versions",
)
"""Runtime tables with bigint identity ids that tests may add rows to."""

UUID_ACTIVITY_TABLES: tuple[str, ...] = ("action_requests", "media_uploads")
"""Runtime tables keyed by UUID whose new rows belong to tests."""


async def _take_activity_snapshot() -> dict[str, Any]:
    settings = get_settings()
    engine = create_async_engine(build_database_url(settings))
    try:
        async with engine.connect() as connection:
            serial: dict[str, int] = {}
            for table in SERIAL_ACTIVITY_TABLES:
                value = await connection.scalar(
                    text(f"SELECT COALESCE(MAX(id), 0) FROM {table}")  # noqa: S608
                )
                serial[table] = int(value or 0)
            action_ids = [
                str(row[0])
                for row in (
                    await connection.execute(
                        text("SELECT id::text FROM action_requests ORDER BY id")
                    )
                ).fetchall()
            ]
            media_ids = [
                str(row[0])
                for row in (
                    await connection.execute(
                        text("SELECT id::text FROM media_uploads ORDER BY id")
                    )
                ).fetchall()
            ]
            order_keys = [
                f"{row[0]}|{row[1]}"
                for row in (
                    await connection.execute(
                        text(
                            "SELECT tenant_code, order_id FROM orders "
                            "ORDER BY tenant_code, order_id"
                        )
                    )
                ).fetchall()
            ]
            conversation_rows = [
                tuple(row)
                for row in (
                    await connection.execute(
                        text(
                            "SELECT tenant_code, phone_e164, last_seq, last_event_at, "
                            "pending_action_json::text, pending_expires_at, "
                            "claim_token::text, claim_expires_at FROM conversations"
                        )
                    )
                ).fetchall()
            ]
            staff_users = [
                str(row[0])
                for row in (
                    await connection.execute(
                        text("SELECT username FROM staff_users ORDER BY username")
                    )
                ).fetchall()
            ]
        return {
            "serial": serial,
            "action_ids": action_ids,
            "media_ids": media_ids,
            "order_keys": order_keys,
            "conversations": conversation_rows,
            "staff_users": staff_users,
        }
    finally:
        await engine.dispose()


async def _delete_excluded(
    connection: AsyncConnection, table: str, column: str, kept: list[str]
) -> None:
    if kept:
        statement = text(
            f"DELETE FROM {table} WHERE {column} NOT IN :kept"  # noqa: S608
        ).bindparams(bindparam("kept", expanding=True))
        await connection.execute(statement, {"kept": kept})
    else:
        await connection.execute(text(f"DELETE FROM {table}"))  # noqa: S608


async def _cleanup_test_activity(snapshot: dict[str, Any]) -> None:
    settings = get_settings()
    engine = create_async_engine(build_database_url(settings))
    try:
        async with engine.begin() as connection:
            await connection.execute(
                text("SET LOCAL session_replication_role = 'replica'")
            )
            serial: dict[str, int] = snapshot["serial"]
            # Child rows first so foreign keys never block cleanup.
            for table in (
                "approvals",
                "provider_calls",
                "llm_usage",
                "audit_events",
                "kpi_messages",
                "handovers",
                "outbox",
                "ingestion_runs",
            ):
                await connection.execute(
                    text(f"DELETE FROM {table} WHERE id > :max_id"),  # noqa: S608
                    {"max_id": serial[table]},
                )
            await _delete_excluded(
                connection,
                "action_requests",
                "id::text",
                list(snapshot["action_ids"]),
            )
            await _delete_excluded(
                connection,
                "media_uploads",
                "id::text",
                list(snapshot["media_ids"]),
            )
            for table in ("decisions", "events"):
                await connection.execute(
                    text(f"DELETE FROM {table} WHERE id > :max_id"),  # noqa: S608
                    {"max_id": serial[table]},
                )
            await connection.execute(
                text("DELETE FROM policy_versions WHERE id > :max_id"),
                {"max_id": serial["policy_versions"]},
            )
            conversation_keys = [
                f"{row[0]}|{row[1]}" for row in snapshot["conversations"]
            ]
            if conversation_keys:
                statement = text(
                    "DELETE FROM conversations "
                    "WHERE (tenant_code || '|' || phone_e164) NOT IN :kept"
                ).bindparams(bindparam("kept", expanding=True))
                await connection.execute(statement, {"kept": conversation_keys})
            else:
                await connection.execute(text("DELETE FROM conversations"))
            for row in snapshot["conversations"]:
                await connection.execute(
                    text(
                        "UPDATE conversations SET last_seq = :last_seq, "
                        "last_event_at = :last_event_at, "
                        "pending_action_json = CAST(:pending_action AS jsonb), "
                        "pending_expires_at = :pending_expires, "
                        "claim_token = CAST(:claim_token AS uuid), "
                        "claim_expires_at = :claim_expires "
                        "WHERE tenant_code = :tenant_code AND phone_e164 = :phone"
                    ),
                    {
                        "tenant_code": row[0],
                        "phone": row[1],
                        "last_seq": row[2],
                        "last_event_at": row[3],
                        "pending_action": row[4],
                        "pending_expires": row[5],
                        "claim_token": row[6],
                        "claim_expires": row[7],
                    },
                )
            order_keys = list(snapshot["order_keys"])
            if order_keys:
                statement = text(
                    "DELETE FROM orders "
                    "WHERE (tenant_code || '|' || order_id) NOT IN :kept"
                ).bindparams(bindparam("kept", expanding=True))
                await connection.execute(statement, {"kept": order_keys})
            else:
                await connection.execute(text("DELETE FROM orders"))
            await _delete_excluded(
                connection,
                "staff_users",
                "username",
                list(snapshot["staff_users"]),
            )
    finally:
        await engine.dispose()


@pytest.fixture(autouse=True)
def cleanup_test_fixture_orders() -> Iterator[None]:
    """Snapshot runtime rows before a test and remove only what it created."""
    snapshot = asyncio.run(_take_activity_snapshot())
    yield
    asyncio.run(_cleanup_test_activity(snapshot))


@pytest.fixture(scope="session", autouse=True)
def applied_schema() -> Iterator[None]:
    """Apply migrations once per session, honestly skipped without the stack."""
    original_env_file = Settings.model_config.get("env_file")
    Settings.model_config["env_file"] = None
    for key, value in COMPOSE_DEV_DEFAULTS.items():
        os.environ.setdefault(key, value)
    # Provider tests must stay hermetic even when the developer shell or the
    # repository .env holds real credentials. Force inert placeholders and
    # clear optional provider keys for the whole integration session.
    for key in (
        "OPENROUTER_API_KEY",
        "OPENROUTER_FALLBACK_API_KEY",
        "GEMINI_API_KEY",
    ):
        os.environ[key] = "integration-placeholder-key"
    for key in (
        "OPENAI_API_KEY",
        "ANTHROPIC_API_KEY",
        "VISION_API_KEY",
        "ASR_API_KEY",
    ):
        os.environ[key] = ""
    # Keep the rest of the integration environment hermetic against the
    # repository .env file too. Tests that need another value monkeypatch it.
    for key, value in (
        ("ENVIRONMENT", "dev"),
        ("DEBUG", "false"),
        ("FAILURE_SEAM_ENABLED", "false"),
        ("SEED_INGEST_ON_START", "false"),
        ("WORKER_ENABLED", "false"),
        ("STAFF_USERS_JSON", "[]"),
        ("STAFF_SESSION_SECRET", "integration-placeholder-signing-secret"),
        ("SITE_ACCESS_USERNAME", ""),
        ("SITE_ACCESS_PASSWORD", ""),
        ("CORS_ALLOWED_ORIGINS", ""),
    ):
        os.environ[key] = value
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
    yield
    if original_env_file is not None:
        Settings.model_config["env_file"] = original_env_file
    get_settings.cache_clear()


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


class OfflineLlmClient:
    """A deterministic offline LLM client for integration tests.

    Complete calls raise AllProvidersDownError so the pipeline fails closed
    to templates (EC-F-04, EC-L-07) without touching any real provider.
    Structured outputs can be scripted per test.
    """

    def __init__(self) -> None:
        self.structured_results: list[BaseModel] = []
        self.text_results: list[str] = []

    def reset_budget(self) -> None:
        """No budget state offline."""

    async def complete_structured(
        self,
        prompt_id: str,
        prompt_version: str,
        messages: tuple[ChatMessage, ...],
        output_model: type[OutputModelT],
        max_output_tokens: int = 500,
        timeout_s: float = 12.0,
        instruction_suffix: str = "",
    ) -> tuple[OutputModelT, CompletionResult]:
        """Return the next scripted result, or fail closed when none."""
        from src.domain.ports import AllProvidersDownError

        _ = prompt_version, messages, max_output_tokens, timeout_s, instruction_suffix
        if self.structured_results:
            scripted = self.structured_results.pop(0)
            result = CompletionResult(
                text=scripted.model_dump_json(),
                prompt_tokens=10,
                completion_tokens=5,
                cached_tokens=0,
                provider="offline",
                model="offline",
                prompt_id=prompt_id,
                latency_ms=1,
            )
            return output_model.model_validate(scripted.model_dump()), result
        raise AllProvidersDownError("offline test client")

    async def complete_text(
        self,
        prompt_id: str,
        prompt_version: str,
        messages: tuple[ChatMessage, ...],
        max_output_tokens: int = 500,
        timeout_s: float = 12.0,
        instruction_suffix: str = "",
    ) -> tuple[str, CompletionResult]:
        """Return the next scripted text, or fail closed when none."""
        from src.domain.ports import AllProvidersDownError

        _ = prompt_version, messages, max_output_tokens, timeout_s, instruction_suffix
        if self.text_results:
            scripted = self.text_results.pop(0)
            result = CompletionResult(
                text=scripted,
                prompt_tokens=10,
                completion_tokens=5,
                cached_tokens=0,
                provider="offline",
                model="offline",
                prompt_id=prompt_id,
                latency_ms=1,
            )
            return scripted, result
        raise AllProvidersDownError("offline test client")


@pytest.fixture()
def offline_llm() -> OfflineLlmClient:
    """The offline client instance a test can script."""
    return OfflineLlmClient()
