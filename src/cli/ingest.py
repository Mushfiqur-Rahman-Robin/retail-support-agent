"""Seed data ingestion command (FR-05, SPEC Section 4.5).

``python -m src.cli.ingest`` reads the byte identical seed copy under
``data/seed/``, runs the pure cleaning pipeline, writes the idempotent
orders, records the run, re-asserts the seed policy versions, and renders
the deterministic cleaning report at docs/reports/data-cleaning-report.md.
The command is dispatch only: cleaning rules live in the domain, writes in
the infrastructure repository (ED-17).
"""

import asyncio
import csv
import hashlib
import io
from datetime import UTC, date, datetime
from pathlib import Path

from sqlalchemy.ext.asyncio import create_async_engine

from src.config import get_settings
from src.domain.ingestion import IngestionReport, clean_orders, render_report_markdown
from src.infrastructure.database import build_database_url
from src.infrastructure.ingestion_repository import (
    SEED_POLICY_SOURCES,
    IngestionRepository,
)
from src.observability import configure_logging, get_logger

SEED_DIRECTORY: Path = Path("data/seed")
"""Repository relative seed location (ED-06, ED-17): a frozen input, never edited."""

SEED_ORDERS_FILENAME: str = "orders.csv"
SEED_REPORT_PATH: Path = Path("docs/reports/data-cleaning-report.md")

logger = get_logger(__name__)

PolicyVersionSeed = tuple[str, int, date, str, str]
"""(tenant_code, version, effective_from, content, seed relative path)."""


def _read_seed_orders() -> tuple[list[dict[str, str]], str]:
    """Read the seed CSV rows and the file's sha256 in one pass."""
    orders_path = SEED_DIRECTORY / SEED_ORDERS_FILENAME
    raw_bytes = orders_path.read_bytes()
    sha256 = hashlib.sha256(raw_bytes).hexdigest()
    raw_text = raw_bytes.decode("utf-8-sig")
    reader = csv.DictReader(io.StringIO(raw_text))
    return list(reader), sha256


def _load_seed_policy_versions() -> list[PolicyVersionSeed]:
    """Load the seed policy contents with their internal effective dates."""
    versions: list[PolicyVersionSeed] = []
    for tenant_code, version, effective_from, relative_path in SEED_POLICY_SOURCES:
        content = (SEED_DIRECTORY / relative_path).read_text(encoding="utf-8")
        versions.append((tenant_code, version, effective_from, content, relative_path))
    return versions


def _write_report(report: IngestionReport) -> None:
    """Render and write the deterministic markdown report."""
    SEED_REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    SEED_REPORT_PATH.write_text(render_report_markdown(report), encoding="utf-8")


async def run_ingestion() -> IngestionReport:
    """Run the full ingestion pass: clean, store, record, report.

    Idempotent by construction (ED-40): a second run over the same seed file
    writes no new order rows, records a fresh run row, and regenerates an
    identical report.
    """
    started_at = datetime.now(UTC)
    raw_rows, sha256 = _read_seed_orders()
    report = clean_orders(raw_rows, sha256)

    settings = get_settings()
    engine = create_async_engine(build_database_url(settings))
    rows_written = 0
    try:
        async with engine.begin() as connection:
            repository = IngestionRepository(connection)
            rows_written = await repository.store_orders(report.stored_orders)
            await repository.store_seed_policy_versions(_load_seed_policy_versions())
            await repository.record_run(
                report, SEED_ORDERS_FILENAME, str(SEED_REPORT_PATH), started_at
            )
    finally:
        await engine.dispose()

    _write_report(report)
    logger.info(
        "ingestion.complete",
        raw_rows=report.raw_row_count,
        fixed=report.fixed_count,
        rejected=report.rejected_count,
        undecided=report.undecided_count,
        rows_written=rows_written,
        report_path=str(SEED_REPORT_PATH),
    )
    return report


def main() -> int:
    """CLI entry point: configure JSON logging and run one ingestion pass."""
    configure_logging(get_settings())
    asyncio.run(run_ingestion())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
