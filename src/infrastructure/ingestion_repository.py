"""Ingestion persistence: idempotent writes for the seed pipeline (FR-05, ED-40).

Every write here is idempotent: orders upsert with ON CONFLICT DO NOTHING so
system mutations survive a seed reload, the ingestion run is an append only
record, and the seed policy versions never change once published (FR-15).
All statements are parameterized (SPEC Section 14).
"""

import json
from collections.abc import Sequence
from datetime import UTC, date, datetime

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from src.domain.ingestion import CleanedOrder, IngestionReport

INSERT_ORDER_SQL = text(
    """
    INSERT INTO orders (tenant_code, order_id, phone_e164, item, qty, total_bdt,
                        order_date, status, payment_method, address, quality_flags)
    VALUES (:tenant_code, :order_id, :phone_e164, :item, :qty, :total_bdt,
            :order_date, :status, :payment_method, NULL,
            CAST(:quality_flags AS jsonb))
    ON CONFLICT (tenant_code, order_id) DO NOTHING
    """
)

INSERT_INGESTION_RUN_SQL = text(
    """
    INSERT INTO ingestion_runs (filename, sha256, started_at, finished_at,
                                fixed, rejected, undecided, report_path)
    VALUES (:filename, :sha256, :started_at, :finished_at,
            :fixed, :rejected, :undecided, :report_path)
    """
)

INSERT_POLICY_VERSION_SQL = text(
    """
    INSERT INTO policy_versions (tenant_code, version, content, effective_from,
                                 active, created_by)
    VALUES (:tenant_code, :version, :content, :effective_from, true, :created_by)
    ON CONFLICT (tenant_code, version) DO NOTHING
    """
)

SEED_POLICY_SOURCES: tuple[tuple[str, int, date, str], ...] = (
    ("aurora", 2, date(2026, 11, 15), "policies/aurora.md"),
    ("bytekart", 1, date(2026, 10, 10), "policies/bytekart.md"),
    ("greenleaf", 1, date(2026, 9, 1), "policies/greenleaf.md"),
)
"""File backed seed versions with their internal effective dates (SPEC 11).

Each entry is (tenant_code, version, effective_from, path relative to the
seed directory). The aurora v1 base (2026-03-01) is owned by the schema seed
migration: the source file carries only the full current text (ED-40).
"""


class IngestionRepository:
    """Database writes for one ingestion pass, all idempotent (ED-40)."""

    def __init__(self, connection: AsyncConnection) -> None:
        """Bind the repository to one connection (one ingestion transaction)."""
        self._connection = connection

    async def store_orders(self, orders: Sequence[CleanedOrder]) -> int:
        """Upsert the cleaned orders, returning how many rows were written.

        ON CONFLICT DO NOTHING keeps the write idempotent: a re-ingest of the
        same file writes zero new rows and never clobbers system mutations
        (ED-40).
        """
        written = 0
        for order in orders:
            result = await self._connection.execute(
                INSERT_ORDER_SQL,
                {
                    "tenant_code": order.tenant_code,
                    "order_id": order.order_id,
                    "phone_e164": order.phone_e164,
                    "item": order.item,
                    "qty": order.qty,
                    "total_bdt": order.total_bdt,
                    "order_date": order.order_date,
                    "status": order.status.value,
                    "payment_method": order.payment_method.value,
                    "quality_flags": json.dumps(
                        order.quality_flags.as_database_payload()
                    ),
                },
            )
            written += result.rowcount
        return written

    async def record_run(
        self,
        report: IngestionReport,
        filename: str,
        report_path: str,
        started_at: datetime,
    ) -> None:
        """Record one ingestion run with its counts and report location."""
        await self._connection.execute(
            INSERT_INGESTION_RUN_SQL,
            {
                "filename": filename,
                "sha256": report.source_sha256,
                "started_at": started_at,
                "finished_at": datetime.now(UTC),
                "fixed": report.fixed_count,
                "rejected": report.rejected_count,
                "undecided": report.undecided_count,
                "report_path": report_path,
            },
        )

    async def store_seed_policy_versions(
        self,
        versions: Sequence[tuple[str, int, date, str, str]],
    ) -> None:
        """Re-assert the file backed seed policy versions, never overwriting.

        Published versions never change (FR-15): ON CONFLICT DO NOTHING, so a
        second ingestion pass writes nothing and a mutated file cannot alter
        a live policy version.
        """
        for tenant_code, version, effective_from, content, _relative_path in versions:
            await self._connection.execute(
                INSERT_POLICY_VERSION_SQL,
                {
                    "tenant_code": tenant_code,
                    "version": version,
                    "content": content,
                    "effective_from": effective_from,
                    "created_by": "seed-ingestion",
                },
            )
