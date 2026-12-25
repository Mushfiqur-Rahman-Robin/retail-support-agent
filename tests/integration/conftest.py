"""Shared fixtures for integration tests (ED-28, t-v1-data-layer).

Integration tests run against the dockerized Postgres and Redis from
docker-compose.dev.yml (host ports 5434 and 6381 per ED-37, or whatever the
ambient environment provides, which is how CI and the compose app service
reach their own database). Credentials fall back to the committed compose dev
defaults; no real secret is ever involved. The session fixture applies
migrations once, so the suite is self-sufficient after the stack is up.
"""

import os
from collections.abc import AsyncGenerator, Iterator
from pathlib import Path
from typing import TypeVar

import asyncpg
import pytest
import pytest_asyncio
from alembic import command
from alembic.config import Config
from pydantic import BaseModel
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncConnection, create_async_engine

from src.config import get_settings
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


@pytest.fixture(autouse=True)
def cleanup_test_fixture_orders() -> Iterator[None]:
    """Remove inserted fixture orders (ORD-9xxxxx) after each test."""
    yield
    import asyncio

    from sqlalchemy import text as sql_text
    from sqlalchemy.ext.asyncio import create_async_engine

    async def cleanup() -> None:
        settings = get_settings()
        engine = create_async_engine(build_database_url(settings))
        try:
            async with engine.begin() as connection:
                await connection.execute(
                    sql_text("SET LOCAL session_replication_role = 'replica'")
                )
                await connection.execute(
                    sql_text(
                        "DELETE FROM outbox WHERE payload->>'action_request_id' IN ("
                        "SELECT id::text FROM action_requests "
                        "WHERE order_id LIKE 'ORD-9%' OR requesting_event_id IN "
                        "(SELECT id FROM events WHERE event_id LIKE 'stf-%'))"
                    )
                )

                await connection.execute(
                    sql_text(
                        "DELETE FROM kpi_messages WHERE event_id IN ("
                        "SELECT id FROM events WHERE event_id LIKE 'anl-%')"
                    )
                )
                await connection.execute(
                    sql_text(
                        "DELETE FROM outbox WHERE payload->>'action_request_id' IN ("
                        "SELECT id::text FROM action_requests "
                        "WHERE requesting_event_id IN ("
                        "SELECT id FROM events WHERE event_id LIKE 'anl-%'))"
                    )
                )
                await connection.execute(
                    sql_text(
                        "DELETE FROM approvals WHERE action_request_id IN ("
                        "SELECT id FROM action_requests WHERE requesting_event_id IN ("
                        "SELECT id FROM events WHERE event_id LIKE 'anl-%'))"
                    )
                )
                await connection.execute(
                    sql_text(
                        "DELETE FROM provider_calls WHERE action_request_id IN ("
                        "SELECT id FROM action_requests WHERE requesting_event_id IN ("
                        "SELECT id FROM events WHERE event_id LIKE 'anl-%'))"
                    )
                )
                await connection.execute(
                    sql_text(
                        "DELETE FROM llm_usage WHERE decision_id IN ("
                        "SELECT id FROM decisions WHERE event_id IN ("
                        "SELECT id FROM events WHERE event_id LIKE 'anl-%'))"
                    )
                )
                await connection.execute(
                    sql_text(
                        "DELETE FROM audit_events WHERE event_id IN ("
                        "SELECT id FROM events WHERE event_id LIKE 'anl-%') "
                        "OR decision_id IN (SELECT id FROM decisions WHERE event_id IN ("
                        "SELECT id FROM events WHERE event_id LIKE 'anl-%')) "
                        "OR action_request_id IN (SELECT id FROM action_requests "
                        "WHERE requesting_event_id IN ("
                        "SELECT id FROM events WHERE event_id LIKE 'anl-%'))"
                    )
                )
                await connection.execute(
                    sql_text(
                        "DELETE FROM action_requests WHERE requesting_event_id IN ("
                        "SELECT id FROM events WHERE event_id LIKE 'anl-%')"
                    )
                )
                await connection.execute(
                    sql_text(
                        "DELETE FROM handovers WHERE requesting_event_id IN ("
                        "SELECT id FROM events WHERE event_id LIKE 'anl-%')"
                    )
                )
                await connection.execute(
                    sql_text(
                        "DELETE FROM decisions WHERE event_id IN ("
                        "SELECT id FROM events WHERE event_id LIKE 'anl-%')"
                    )
                )
                await connection.execute(
                    sql_text("DELETE FROM events WHERE event_id LIKE 'anl-%'")
                )
                await connection.execute(
                    sql_text(
                        "DELETE FROM approvals WHERE action_request_id IN ("
                        "SELECT id FROM action_requests "
                        "WHERE order_id LIKE 'ORD-9%' OR requesting_event_id IN "
                        "(SELECT id FROM events WHERE event_id LIKE 'stf-%'))"
                    )
                )
                await connection.execute(
                    sql_text(
                        "DELETE FROM provider_calls WHERE action_request_id IN ("
                        "SELECT id FROM action_requests "
                        "WHERE order_id LIKE 'ORD-9%' OR requesting_event_id IN "
                        "(SELECT id FROM events WHERE event_id LIKE 'stf-%'))"
                    )
                )
                await connection.execute(
                    sql_text(
                        "DELETE FROM audit_events WHERE action_request_id IN ("
                        "SELECT id FROM action_requests "
                        "WHERE order_id LIKE 'ORD-9%' OR requesting_event_id IN "
                        "(SELECT id FROM events WHERE event_id LIKE 'stf-%')) "
                        "OR payload->>'order_id' LIKE 'ORD-9%' "
                        "OR payload->>'action_request_id' IN ("
                        "SELECT id::text FROM action_requests "
                        "WHERE order_id LIKE 'ORD-9%' OR requesting_event_id IN "
                        "(SELECT id FROM events WHERE event_id LIKE 'stf-%'))"
                    )
                )
                await connection.execute(
                    sql_text(
                        "DELETE FROM action_requests WHERE order_id LIKE 'ORD-9%' "
                        "OR requesting_event_id IN "
                        "(SELECT id FROM events WHERE event_id LIKE 'stf-%')"
                    )
                )
                await connection.execute(
                    sql_text("DELETE FROM orders WHERE order_id LIKE 'ORD-9%'")
                )
                await connection.execute(
                    sql_text(
                        "DELETE FROM outbox WHERE payload ? 'action_request_id' "
                        "AND NOT EXISTS (SELECT 1 FROM action_requests a "
                        "WHERE a.id::text = outbox.payload->>'action_request_id')"
                    )
                )
        finally:
            await engine.dispose()

    try:
        asyncio.run(cleanup())
    except Exception:  # noqa: BLE001 - cleanup best effort if stack is down
        return


@pytest.fixture(scope="session", autouse=True)
def applied_schema() -> None:
    """Apply migrations once per session, honestly skipped without the stack."""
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
