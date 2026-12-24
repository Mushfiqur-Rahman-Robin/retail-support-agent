"""Seed ingestion integration test (FR-05, SEED-1).

The test runs the real pipeline against the compose Postgres and asserts the
PRD pinned inventory: 185 raw rows, 1 exact duplicate, 1 negative total, 1
impossible date, 27 raw missing status rows resolving to 26 unique unknown
orders. It is deterministic on a fresh database and on an already ingested
one, because the pipeline is idempotent (ED-40).
"""

from pathlib import Path

import pytest
from sqlalchemy import URL, text
from sqlalchemy.ext.asyncio import AsyncConnection, create_async_engine

from src.cli.ingest import SEED_REPORT_PATH, run_ingestion
from src.config import get_settings
from src.infrastructure.database import build_database_url

pytestmark = pytest.mark.integration

EXPECTED_ORDER_COUNT = 182
EXPECTED_FIXED = 157
EXPECTED_REJECTED = 2
EXPECTED_UNDECIDED = 26


async def _fetch_scalars(connection: AsyncConnection, statement: str) -> list[int]:
    rows = await connection.execute(text(statement))
    return [int(row[0]) for row in rows.fetchall()]


class TestSeedIngestion:
    async def test_pipeline_produces_the_prd_inventory(self) -> None:
        report = await run_ingestion()
        assert report.raw_row_count == 185
        assert report.fixed_count == EXPECTED_FIXED
        assert report.rejected_count == EXPECTED_REJECTED
        assert report.undecided_count == EXPECTED_UNDECIDED
        assert (
            report.fixed_count + report.rejected_count + report.undecided_count
            == report.raw_row_count
        )
        rejected = {
            (decision.order_id, decision.reason.value if decision.reason else "")
            for decision in report.decisions
            if decision.outcome.value == "rejected"
        }
        assert rejected == {
            ("ORD-1005", "negative_total"),
            ("ORD-1010", "impossible_date"),
        }

    async def test_database_holds_the_expected_rows(self) -> None:
        await run_ingestion()
        settings = get_settings()
        database_url: URL = build_database_url(settings)
        engine = create_async_engine(database_url)
        try:
            async with engine.connect() as connection:
                order_counts = await _fetch_scalars(
                    connection, "SELECT count(*) FROM orders"
                )
                assert order_counts == [EXPECTED_ORDER_COUNT]
                unknown_counts = await _fetch_scalars(
                    connection,
                    "SELECT count(*) FROM orders WHERE status = 'unknown'",
                )
                assert unknown_counts == [EXPECTED_UNDECIDED]
                rejected_counts = await _fetch_scalars(
                    connection,
                    "SELECT count(*) FROM orders "
                    "WHERE order_id = 'ORD-1005' AND tenant_code = 'aurora'",
                )
                assert rejected_counts == [0]
                tenant_counts = await _fetch_scalars(
                    connection, "SELECT count(*) FROM tenants"
                )
                assert tenant_counts == [3]
                policy_counts = await _fetch_scalars(
                    connection, "SELECT count(*) FROM policy_versions"
                )
                assert policy_counts == [4]
        finally:
            await engine.dispose()

    async def test_second_run_is_idempotent_and_report_is_deterministic(self) -> None:
        first_report_bytes = SEED_REPORT_PATH.read_text(encoding="utf-8")
        await run_ingestion()
        second_report_bytes = SEED_REPORT_PATH.read_text(encoding="utf-8")
        assert first_report_bytes == second_report_bytes
        assert "## Rejected rows" in second_report_bytes
        assert "negative_total" in second_report_bytes
        assert "impossible_date" in second_report_bytes

    async def test_report_file_is_at_the_documented_path(self) -> None:
        _ = await run_ingestion()
        repository_root = Path(__file__).resolve().parents[2]
        assert (
            repository_root / "docs" / "reports" / "data-cleaning-report.md"
        ).is_file()
