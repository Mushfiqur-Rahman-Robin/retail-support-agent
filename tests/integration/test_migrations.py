"""Migration tests: upgrade and downgrade on a throwaway database (DATA-1).

These tests run alembic against a dedicated migration test database that this
module creates and drops itself. The developer's dev database is never
dropped or downgraded here (MUST_DO Section 4 forbids destroying volumes);
the throwaway database is a clearly named test artifact. The tests are sync
so Alembic's own asyncio handling works inside pytest.
"""

import asyncio
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import URL, text
from sqlalchemy.ext.asyncio import create_async_engine

from src.config import get_settings
from src.infrastructure.database import build_database_url

MIGRATION_TEST_DB: str = "retail_support_migration_test"

EXPECTED_TABLES: frozenset[str] = frozenset(
    {
        "tenants",
        "policy_versions",
        "staff_users",
        "orders",
        "ingestion_runs",
        "events",
        "conversations",
        "decisions",
        "action_requests",
        "handovers",
        "approvals",
        "provider_calls",
        "audit_events",
        "llm_usage",
        "kpi_messages",
        "outbox",
        "media_uploads",
    }
)

EXPECTED_ENUMS: frozenset[str] = frozenset(
    {
        "order_status",
        "payment_method",
        "event_status",
        "decision_intent",
        "reply_language",
        "guardrail_verdict",
        "decision_outcome",
        "action_request_type",
        "action_status",
        "provider_outcome",
        "staff_role",
        "outbox_topic",
        "outbox_status",
        "audit_actor_type",
        "llm_call_type",
        "llm_outcome",
        "handover_priority",
        "handover_state",
        "approval_decision",
        "media_kind",
        "vision_verdict",
        "message_type",
        "message_kind",
    }
)


def _alembic_config() -> Config:
    repository_root = Path(__file__).resolve().parents[2]
    alembic_config = Config(str(repository_root / "alembic.ini"))
    alembic_config.set_main_option(
        "script_location", str(repository_root / "src" / "alembic")
    )
    return alembic_config


async def _run_with_autocommit(statement: str) -> None:
    settings = get_settings()
    engine = create_async_engine(
        build_database_url(settings).set(database="postgres"),
        isolation_level="AUTOCOMMIT",
    )
    try:
        async with engine.connect() as connection:
            await connection.execute(text(statement))
    finally:
        await engine.dispose()


async def _database_exists(database_name: str) -> bool:
    settings = get_settings()
    engine = create_async_engine(
        build_database_url(settings).set(database="postgres"),
        isolation_level="AUTOCOMMIT",
    )
    try:
        async with engine.connect() as connection:
            row = await connection.execute(
                text("SELECT 1 FROM pg_database WHERE datname = :name"),
                {"name": database_name},
            )
            return row.scalar() is not None
    finally:
        await engine.dispose()


async def _table_names(database_url: URL) -> set[str]:
    engine = create_async_engine(database_url)
    try:
        async with engine.connect() as connection:
            rows = await connection.execute(
                text("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
            )
            return {str(row[0]) for row in rows.fetchall()}
    finally:
        await engine.dispose()


async def _type_names(database_url: URL) -> set[str]:
    engine = create_async_engine(database_url)
    try:
        async with engine.connect() as connection:
            rows = await connection.execute(
                text(
                    "SELECT typname FROM pg_type "
                    "JOIN pg_namespace ON typnamespace = pg_namespace.oid "
                    "WHERE pg_namespace.nspname = 'public' "
                    "AND typtype = 'e'"
                )
            )
            return {str(row[0]) for row in rows.fetchall()}
    finally:
        await engine.dispose()


async def _seed_counts(database_url: URL) -> tuple[int, int]:
    engine = create_async_engine(database_url)
    try:
        async with engine.connect() as connection:
            tenant_rows = await connection.execute(text("SELECT count(*) FROM tenants"))
            policy_rows = await connection.execute(
                text(
                    "SELECT count(*) FROM policy_versions "
                    "WHERE created_by = 'seed-migration'"
                )
            )
            tenant_count = int(tenant_rows.scalar_one())
            policy_count = int(policy_rows.scalar_one())
            return tenant_count, policy_count
    finally:
        await engine.dispose()


async def _reloptions_for(database_url: URL, table_name: str) -> str:
    engine = create_async_engine(database_url)
    try:
        async with engine.connect() as connection:
            rows = await connection.execute(
                text(
                    "SELECT reloptions FROM pg_class "
                    "WHERE relname = :name AND relkind = 'r'"
                ),
                {"name": table_name},
            )
            reloptions = rows.scalar_one_or_none()
            return "" if reloptions is None else " ".join(list(reloptions))
    finally:
        await engine.dispose()


async def _audit_trigger_guard_active(database_url: URL) -> bool:
    engine = create_async_engine(database_url)
    try:
        async with engine.connect() as connection:
            rows = await connection.execute(
                text(
                    "SELECT count(*) FROM pg_trigger "
                    "WHERE tgrelid = 'audit_events'::regclass "
                    "AND tgname = 'audit_events_append_only'"
                )
            )
            return int(rows.scalar_one()) == 1
    finally:
        await engine.dispose()


async def _bonus_media_schema_exists(database_url: URL) -> bool:
    engine = create_async_engine(database_url)
    try:
        async with engine.connect() as connection:
            rows = await connection.execute(
                text(
                    "SELECT column_name FROM information_schema.columns "
                    "WHERE table_name = 'action_requests' "
                    "AND column_name IN ('vision_verdict', 'vision_reason', "
                    "'image_reference', 'image_media_type', 'vision_checked_at')"
                )
            )
            columns = {str(row[0]) for row in rows.fetchall()}
            table_rows = await connection.execute(
                text(
                    "SELECT table_name FROM information_schema.tables "
                    "WHERE table_name = 'media_uploads'"
                )
            )
            event_rows = await connection.execute(
                text(
                    "SELECT column_name FROM information_schema.columns "
                    "WHERE table_name = 'events' AND column_name IN "
                    "('voice_reference', 'image_reference')"
                )
            )
            event_columns = {str(row[0]) for row in event_rows.fetchall()}
            return (
                len(columns) == 5
                and table_rows.first() is not None
                and len(event_columns) == 2
            )
    finally:
        await engine.dispose()


async def _staff_tenant_column_exists(database_url: URL) -> bool:
    engine = create_async_engine(database_url)
    try:
        async with engine.connect() as connection:
            rows = await connection.execute(
                text(
                    "SELECT is_nullable FROM information_schema.columns "
                    "WHERE table_name = 'staff_users' AND column_name = 'tenant_code'"
                )
            )
            row = rows.first()
            return row is not None and str(row[0]) == "YES"
    finally:
        await engine.dispose()


async def _message_type_schema_exists(database_url: URL) -> bool:
    engine = create_async_engine(database_url)
    try:
        async with engine.connect() as connection:
            rows = await connection.execute(
                text(
                    "SELECT column_name, data_type, udt_name, is_nullable "
                    "FROM information_schema.columns "
                    "WHERE table_name = 'events' "
                    "AND column_name IN ('message_type', 'message_kinds')"
                )
            )
            columns = {
                str(row[0]): (str(row[1]), str(row[2]), str(row[3]))
                for row in rows.fetchall()
            }
            constraint = await connection.execute(
                text(
                    "SELECT count(*) FROM pg_constraint "
                    "WHERE conname = 'events_message_kind_consistency'"
                )
            )
            index = await connection.execute(
                text(
                    "SELECT count(*) FROM pg_indexes "
                    "WHERE indexname = 'ix_events_tenant_message_type'"
                )
            )
            return (
                columns
                == {
                    "message_type": ("USER-DEFINED", "message_type", "NO"),
                    "message_kinds": ("ARRAY", "_message_kind", "NO"),
                }
                and int(constraint.scalar_one()) == 1
                and int(index.scalar_one()) == 1
            )
    finally:
        await engine.dispose()


async def _llm_call_type_labels(database_url: URL) -> set[str]:
    engine = create_async_engine(database_url)
    try:
        async with engine.connect() as connection:
            rows = await connection.execute(
                text(
                    "SELECT e.enumlabel FROM pg_enum e "
                    "JOIN pg_type t ON t.oid = e.enumtypid "
                    "WHERE t.typname = 'llm_call_type'"
                )
            )
            return {str(row[0]) for row in rows.fetchall()}
    finally:
        await engine.dispose()


async def _photo_required_schema_exists(database_url: URL) -> bool:
    engine = create_async_engine(database_url)
    try:
        async with engine.connect() as connection:
            rows = await connection.execute(
                text(
                    "SELECT data_type, is_nullable, column_default "
                    "FROM information_schema.columns "
                    "WHERE table_name = 'action_requests' "
                    "AND column_name = 'is_photo_required'"
                )
            )
            row = rows.first()
            return row is not None and tuple(str(value) for value in row) == (
                "boolean",
                "NO",
                "false",
            )
    finally:
        await engine.dispose()


@pytest.mark.integration
def test_upgrade_head_creates_the_full_schema_and_downgrade_clears_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("POSTGRES_DB", MIGRATION_TEST_DB)
    get_settings.cache_clear()
    try:
        asyncio.run(
            _run_with_autocommit(f"DROP DATABASE IF EXISTS {MIGRATION_TEST_DB}")
        )
        asyncio.run(_run_with_autocommit(f"CREATE DATABASE {MIGRATION_TEST_DB}"))
        alembic_config = _alembic_config()
        command.upgrade(alembic_config, "head")

        async def verify_upgraded() -> None:
            settings = get_settings()
            url = build_database_url(settings)
            tables = await _table_names(url)
            assert tables >= EXPECTED_TABLES
            enum_names = await _type_names(url)
            assert enum_names >= EXPECTED_ENUMS
            tenant_count, policy_count = await _seed_counts(url)
            assert tenant_count == 3
            assert policy_count == 4
            for churn_table in ("events", "outbox"):
                reloptions = await _reloptions_for(url, churn_table)
                assert "autovacuum_vacuum_scale_factor=0.02" in reloptions
            assert await _audit_trigger_guard_active(url) is True
            assert await _staff_tenant_column_exists(url) is True
            assert await _bonus_media_schema_exists(url) is True
            assert await _message_type_schema_exists(url) is True
            assert await _photo_required_schema_exists(url) is True
            assert await _llm_call_type_labels(url) >= {
                "language",
                "intent",
                "composer",
                "guardrail_in",
                "guardrail_out",
                "embedding",
                "vision",
                "speech",
            }

        asyncio.run(verify_upgraded())

        command.downgrade(_alembic_config(), "base")

        async def verify_downgraded() -> None:
            settings = get_settings()
            url = build_database_url(settings)
            # Alembic keeps its own bookkeeping table across a full downgrade;
            # every domain table and enum is gone.
            assert await _table_names(url) == {"alembic_version"}
            assert await _type_names(url) == set()

        asyncio.run(verify_downgraded())
    finally:
        asyncio.run(
            _run_with_autocommit(f"DROP DATABASE IF EXISTS {MIGRATION_TEST_DB}")
        )
        get_settings.cache_clear()


@pytest.mark.integration
def test_seed_policy_versions_carry_the_internal_effective_dates(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("POSTGRES_DB", MIGRATION_TEST_DB)
    get_settings.cache_clear()
    try:
        asyncio.run(
            _run_with_autocommit(f"DROP DATABASE IF EXISTS {MIGRATION_TEST_DB}")
        )
        asyncio.run(_run_with_autocommit(f"CREATE DATABASE {MIGRATION_TEST_DB}"))
        command.upgrade(_alembic_config(), "head")

        async def verify_seed_dates() -> None:
            settings = get_settings()
            engine = create_async_engine(build_database_url(settings))
            try:
                async with engine.connect() as connection:
                    rows = await connection.execute(
                        text(
                            "SELECT tenant_code, version, effective_from "
                            "FROM policy_versions ORDER BY tenant_code, version"
                        )
                    )
                    seed_rows = rows.fetchall()
                    assert [
                        (str(row[0]), int(row[1]), str(row[2])) for row in seed_rows
                    ] == [
                        ("aurora", 1, "2026-03-01"),
                        ("aurora", 2, "2026-11-15"),
                        ("bytekart", 1, "2026-10-10"),
                        ("greenleaf", 1, "2026-09-01"),
                    ]
            finally:
                await engine.dispose()

        asyncio.run(verify_seed_dates())
    finally:
        asyncio.run(
            _run_with_autocommit(f"DROP DATABASE IF EXISTS {MIGRATION_TEST_DB}")
        )
        get_settings.cache_clear()


@pytest.mark.integration
def test_upgrade_0005_backfills_existing_event_message_types(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("POSTGRES_DB", MIGRATION_TEST_DB)
    get_settings.cache_clear()
    try:
        asyncio.run(
            _run_with_autocommit(f"DROP DATABASE IF EXISTS {MIGRATION_TEST_DB}")
        )
        asyncio.run(_run_with_autocommit(f"CREATE DATABASE {MIGRATION_TEST_DB}"))
        alembic_config = _alembic_config()
        command.upgrade(alembic_config, "0004")

        async def seed_legacy_events() -> None:
            settings = get_settings()
            engine = create_async_engine(build_database_url(settings))
            try:
                async with engine.begin() as connection:
                    rows = (
                        ("legacy-text", "hello", None, None),
                        ("legacy-image", "", "img-ref", None),
                        ("legacy-voice", "transcript", None, "voice-ref"),
                        (
                            "legacy-voice-text",
                            "transcript\nCustomer typed note: please help",
                            None,
                            "voice-ref-2",
                        ),
                        ("legacy-image-voice", "", "img-ref-2", "voice-ref-3"),
                        (
                            "legacy-all",
                            "transcript\nCustomer typed note: all three",
                            "img-ref-3",
                            "voice-ref-4",
                        ),
                    )
                    for event_id, body, image_ref, voice_ref in rows:
                        await connection.execute(
                            text(
                                "INSERT INTO events (tenant_code, event_id, "
                                "from_phone_e164, seq, sent_at, text, "
                                "image_reference, voice_reference) VALUES "
                                "('aurora', :event_id, '+8801711000001', 1, "
                                "now(), :body, :image_ref, :voice_ref)"
                            ),
                            {
                                "event_id": event_id,
                                "body": body,
                                "image_ref": image_ref,
                                "voice_ref": voice_ref,
                            },
                        )
            finally:
                await engine.dispose()

        asyncio.run(seed_legacy_events())
        command.upgrade(alembic_config, "head")

        async def verify_backfill() -> None:
            settings = get_settings()
            engine = create_async_engine(build_database_url(settings))
            try:
                async with engine.connect() as connection:
                    rows = await connection.execute(
                        text(
                            "SELECT event_id, message_type::text, "
                            "message_kinds::text[] FROM events "
                            "ORDER BY event_id"
                        )
                    )
                    classified = {
                        str(row[0]): (str(row[1]), tuple(row[2]))
                        for row in rows.fetchall()
                    }
                assert classified == {
                    "legacy-all": ("mixed", ("text", "image", "voice")),
                    "legacy-image": ("image", ("image",)),
                    "legacy-image-voice": ("mixed", ("image", "voice")),
                    "legacy-text": ("text", ("text",)),
                    "legacy-voice": ("voice", ("voice",)),
                    "legacy-voice-text": ("mixed", ("text", "voice")),
                }
            finally:
                await engine.dispose()

        asyncio.run(verify_backfill())
    finally:
        asyncio.run(
            _run_with_autocommit(f"DROP DATABASE IF EXISTS {MIGRATION_TEST_DB}")
        )
        get_settings.cache_clear()
