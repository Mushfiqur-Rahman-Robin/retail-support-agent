"""Load test runner: provision fixtures, run Locust, check invariants, report.

Run from the repository root:

    python -m load.run

The runner creates run scoped synthetic orders and one pending approval
request, runs the fifty user webhook scenario and the two approver race
through ``load/locustfile.py``, waits for the background workers to drain,
checks the post run invariants against the datastore and mock provider
ledger, writes ``docs/reports/load-test-report.md`` and removes the run's
fixture rows. It exits non zero when any invariant fails or the configured
latency and error thresholds are crossed.
"""

import argparse
import asyncio
import csv
import os
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from load.fixtures import (
    LoadRun,
    cleanup_load_fixtures,
    create_load_fixtures,
    write_fixtures_file,
)
from load.invariants import (
    ActionHealth,
    DbSnapshot,
    EventAccounting,
    HealthCheck,
    InvariantResult,
    LeakScan,
    LedgerScan,
    RaceScan,
    capture_health_snapshot,
    check_database_health,
    check_event_accounting,
    scan_approval_race,
    scan_cross_tenant_replies,
    scan_provider_ledger,
    settle_open_quotes,
    wait_for_inflight_requests,
    wait_for_quiescence,
)
from load.report import LoadReportData, LocustMetrics, render_report
from src.config import Settings, get_settings
from src.observability import configure_logging, get_logger

logger = get_logger(__name__)

DEFAULT_REPORT_PATH: Path = Path("docs/reports/load-test-report.md")
"""Committed location of the load test report (SPEC Section 17)."""

LOCUST_FILE: Path = Path("load/locustfile.py")
"""The Locust scenarios file."""

RACE_RUN_TIME_SECONDS: int = 8
"""Short run window for the two approver race after both log in."""

LOCUST_STOP_TIMEOUT_GRACE_SECONDS: int = 120
"""Extra time allowed after the configured run time before killing Locust."""

MIX_TARGET_DUPLICATE_RATE: float = 0.20
"""Target duplicate delivery share from SPEC Section 17."""

MIX_TARGET_OUT_OF_ORDER_RATE: float = 0.10
"""Target late out-of-order arrival share from SPEC Section 17."""

MIX_TOLERANCE: float = 0.04
"""Absolute tolerance for realized random traffic mix in a five minute run."""

LATENCY_TAIL_GRACE_MS: int = 2000
"""Allowed p99 grace above the reply budget before flagging a gap hold tail."""


@dataclass(frozen=True)
class RunnerOptions:
    """Resolved command line options for one load run."""

    users: int
    spawn_rate: float
    duration_seconds: int
    report_path: Path


@dataclass(frozen=True)
class LocustRunResult:
    """Captured outcome of one Locust subprocess."""

    return_code: int
    metrics: LocustMetrics | None
    output: str


def parse_options(settings: Settings) -> RunnerOptions:
    """Parse optional overrides, defaulting to the typed Settings values."""
    parser = argparse.ArgumentParser(
        description="Run the Locust load test and write the load report."
    )
    parser.add_argument("--users", type=int, default=settings.load_users)
    parser.add_argument("--spawn-rate", type=float, default=settings.load_spawn_rate)
    parser.add_argument(
        "--duration-seconds",
        type=int,
        default=settings.load_duration_seconds,
    )
    parser.add_argument(
        "--report-path",
        type=Path,
        default=DEFAULT_REPORT_PATH,
    )
    args = parser.parse_args()
    return RunnerOptions(
        users=int(args.users),
        spawn_rate=float(args.spawn_rate),
        duration_seconds=int(args.duration_seconds),
        report_path=Path(args.report_path),
    )


def _to_float(value: str | None) -> float:
    """Parse a numeric CSV cell, returning zero for blank cells."""
    if value is None:
        return 0.0
    stripped = value.strip()
    if not stripped:
        return 0.0
    try:
        return float(stripped)
    except ValueError:
        return 0.0


def read_locust_stats(path: Path) -> LocustMetrics | None:
    """Read the aggregated row of a Locust CSV statistics file."""
    if not path.exists():
        return None
    with path.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    aggregated = next(
        (row for row in rows if row.get("Name") == "Aggregated"),
        rows[-1] if rows else None,
    )
    if aggregated is None:
        return None
    request_count = int(_to_float(aggregated.get("Request Count")))
    failure_count = int(_to_float(aggregated.get("Failure Count")))
    error_rate = failure_count / request_count if request_count > 0 else 1.0
    return LocustMetrics(
        request_count=request_count,
        failure_count=failure_count,
        error_rate=error_rate,
        requests_per_second=_to_float(aggregated.get("Requests/s")),
        average_ms=_to_float(aggregated.get("Average Response Time")),
        median_ms=_to_float(aggregated.get("50%"))
        or _to_float(aggregated.get("Median Response Time")),
        p95_ms=_to_float(aggregated.get("95%")),
        p99_ms=_to_float(aggregated.get("99%")),
        maximum_ms=_to_float(aggregated.get("Max Response Time")),
    )


def run_locust(
    *,
    user_class: str,
    users: int,
    spawn_rate: float,
    run_time_seconds: int,
    host: str,
    extra_env: dict[str, str],
    csv_prefix: Path,
    log_path: Path,
) -> LocustRunResult:
    """Run one headless Locust scenario and parse its aggregate statistics."""
    command = [
        sys.executable,
        "-m",
        "locust",
        "-f",
        str(LOCUST_FILE),
        "--headless",
        "--users",
        str(users),
        "--spawn-rate",
        str(spawn_rate),
        "--run-time",
        f"{run_time_seconds}s",
        "--host",
        host,
        "--csv",
        str(csv_prefix),
        "--only-summary",
        "--logfile",
        str(log_path),
        user_class,
    ]
    environment = dict(os.environ)
    environment.update(extra_env)
    timeout = run_time_seconds + LOCUST_STOP_TIMEOUT_GRACE_SECONDS
    try:
        completed = subprocess.run(  # noqa: S603 - fixed argument list, no shell
            command,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
            env=environment,
        )
        output = (completed.stdout + "\n" + completed.stderr).strip()
        code = completed.returncode
    except subprocess.TimeoutExpired as error:
        output = f"locust timed out after {timeout}s: {error}"
        code = 124
    stats_path = Path(f"{csv_prefix}_stats.csv")
    metrics = read_locust_stats(stats_path)
    return LocustRunResult(return_code=code, metrics=metrics, output=output)


def _build_invariants(
    *,
    settings: Settings,
    webhook: LocustRunResult,
    race_result: LocustRunResult,
    accounting: EventAccounting,
    action_health: ActionHealth,
    race: RaceScan,
    leaks: LeakScan,
    ledger: LedgerScan,
    health: HealthCheck,
) -> tuple[tuple[InvariantResult, ...], tuple[str, ...]]:
    """Build the named invariant verdicts and the overall failure list."""
    invariants: list[InvariantResult] = []
    failures: list[str] = []

    events_ok = (
        accounting.received == 0
        and accounting.collision == 0
        and accounting.rejected == 0
        and accounting.missing_decisions == 0
        and accounting.duplicate_decision_events == 0
        and accounting.decisions == accounting.total_events
        and accounting.processed + accounting.duplicate == accounting.total_events
        and accounting.total_events > 0
    )
    events_detail = (
        f"{accounting.total_events} events, {accounting.decisions} decisions, "
        f"{accounting.received} received, {accounting.missing_decisions} missing"
    )
    invariants.append(InvariantResult("All events accounted", events_ok, events_detail))
    if not events_ok:
        failures.append(f"all events accounted: {events_detail}")

    leaks_ok = not leaks.findings
    invariants.append(
        InvariantResult(
            "Zero cross tenant content",
            leaks_ok,
            f"{leaks.replies_scanned} replies scanned, {len(leaks.findings)} finding(s)",
        )
    )
    if not leaks_ok:
        failures.append(f"cross tenant scan: {len(leaks.findings)} finding(s)")

    ledger_ok = not ledger.findings
    invariants.append(
        InvariantResult(
            "Zero double refunds",
            ledger_ok,
            f"{ledger.orders_checked} orders checked, {ledger.ledger_records} ledger records, "
            f"{len(ledger.findings)} finding(s)",
        )
    )
    if not ledger_ok:
        failures.append(f"double refund scan: {len(ledger.findings)} finding(s)")

    actions_ok = (
        action_health.pending_actions == 0 and action_health.pending_outbox_jobs == 0
    )
    actions_detail = (
        f"{action_health.total_actions} actions, {action_health.pending_actions} pending, "
        f"{action_health.pending_outbox_jobs} pending outbox jobs after "
        f"{action_health.waited_seconds}s"
    )
    invariants.append(
        InvariantResult("No stuck actions or outbox jobs", actions_ok, actions_detail)
    )
    if not actions_ok:
        failures.append(f"stuck actions: {actions_detail}")

    race_ok = not race.findings and (
        race_result.metrics is not None
        and race_result.metrics.request_count >= 2
        and race_result.metrics.failure_count == 0
    )
    race_detail = (
        f"approvals={race.approvals_count}, decided={race.approval_decided_audits}, "
        f"conflicts={race.conflict_audits}, outbox={race.refund_execute_jobs}, "
        f"final={race.action_status}"
    )
    invariants.append(InvariantResult("Approval race serialized", race_ok, race_detail))
    if not race_ok:
        failures.append(f"approval race: {race_detail}")

    health_ok = not health.findings
    health_detail = (
        f"outbox depth {health.pending_outbox_depth}, oldest pending "
        f"{health.oldest_pending_seconds}s, max dead tuples "
        f"{max(health.dead_tuples.values(), default=0)}, WAL growth "
        f"{health.wal_growth_bytes} bytes"
    )
    invariants.append(
        InvariantResult("Outbox and WAL health", health_ok, health_detail)
    )
    if not health_ok:
        failures.append(f"database health: {health_detail}")

    webhook_metrics = webhook.metrics
    if webhook.return_code != 0:
        failures.append(
            f"locust webhook run exited with code {webhook.return_code}: "
            f"{webhook.output[-400:]}"
        )
    if webhook_metrics is None:
        invariants.append(
            InvariantResult("Webhook traffic completed", False, "no Locust stats")
        )
        failures.append("locust webhook run produced no statistics")
    else:
        error_ok = webhook_metrics.error_rate <= settings.load_max_error_rate
        invariants.append(
            InvariantResult(
                "Error rate under threshold",
                error_ok,
                f"{webhook_metrics.error_rate * 100:.2f}% <= "
                f"{settings.load_max_error_rate * 100:.2f}%",
            )
        )
        if not error_ok:
            failures.append(
                f"error rate {webhook_metrics.error_rate * 100:.2f}% above "
                f"{settings.load_max_error_rate * 100:.2f}%"
            )
        budget_ms = float(settings.reply_latency_budget_s * 1000)
        latency_ok = webhook_metrics.p95_ms <= budget_ms
        invariants.append(
            InvariantResult(
                "Latency p95 under budget",
                latency_ok,
                f"{webhook_metrics.p95_ms:.1f} ms <= {budget_ms:.0f} ms",
            )
        )
        if not latency_ok:
            failures.append(
                f"latency p95 {webhook_metrics.p95_ms:.1f} ms above {budget_ms:.0f} ms"
            )
        if webhook_metrics.request_count == 0:
            failures.append("locust webhook run sent zero requests")
        else:
            request_count = webhook_metrics.request_count
            duplicate_deliveries = max(0, request_count - accounting.total_events)
            duplicate_rate = duplicate_deliveries / request_count
            out_of_order_rate = accounting.late_arrivals / request_count
            mix_ok = (
                abs(duplicate_rate - MIX_TARGET_DUPLICATE_RATE) <= MIX_TOLERANCE
                and abs(out_of_order_rate - MIX_TARGET_OUT_OF_ORDER_RATE)
                <= MIX_TOLERANCE
            )
            invariants.append(
                InvariantResult(
                    "Load mix target",
                    mix_ok,
                    f"{duplicate_rate * 100:.1f}% duplicate deliveries, "
                    f"{out_of_order_rate * 100:.1f}% late out-of-order "
                    "(targets 20% and 10%)",
                )
            )
            if not mix_ok:
                failures.append(
                    f"load mix: {duplicate_rate * 100:.1f}% duplicates, "
                    f"{out_of_order_rate * 100:.1f}% out of order"
                )
            p99_limit_ms = budget_ms + LATENCY_TAIL_GRACE_MS
            tail_ok = webhook_metrics.p99_ms <= p99_limit_ms
            invariants.append(
                InvariantResult(
                    "Reply tail inside budget",
                    tail_ok,
                    f"p99 {webhook_metrics.p99_ms:.1f} ms <= {p99_limit_ms:.0f} ms",
                )
            )
            if not tail_ok:
                failures.append(
                    f"latency p99 {webhook_metrics.p99_ms:.1f} ms above {p99_limit_ms:.0f} ms"
                )
    if race_result.return_code != 0:
        failures.append(
            f"locust race run exited with code {race_result.return_code}: "
            f"{race_result.output[-300:]}"
        )
    for finding in leaks.findings + ledger.findings + race.findings + health.findings:
        failures.append(finding)
    return tuple(invariants), tuple(dict.fromkeys(failures))


async def _collect_after_load(
    settings: Settings,
    load_run: LoadRun,
    before: DbSnapshot,
) -> tuple[ActionHealth, EventAccounting, RaceScan, LeakScan, LedgerScan, HealthCheck]:
    """Wait for quiescence and collect every post run invariant measurement."""
    await wait_for_inflight_requests(settings, load_run)
    closed_quotes = await settle_open_quotes(settings, load_run)
    if closed_quotes:
        logger.info("load.open_quotes_settled", count=closed_quotes)
    action_health = await wait_for_quiescence(settings, load_run)
    accounting = await check_event_accounting(settings, load_run)
    race = await scan_approval_race(settings, load_run)
    leaks = await scan_cross_tenant_replies(settings, load_run)
    ledger = await scan_provider_ledger(settings, action_health.actions)
    after = await capture_health_snapshot(settings)
    health = await check_database_health(settings, before, after)
    return action_health, accounting, race, leaks, ledger, health


def main() -> int:
    """Run the full load harness and return the process exit code."""
    settings = get_settings()
    configure_logging(settings)
    options = parse_options(settings)
    before = asyncio.run(capture_health_snapshot(settings))
    load_run = asyncio.run(create_load_fixtures(settings))
    logger.info(
        "load.fixtures_created",
        run_id=load_run.run_id,
        fixtures=len(load_run.fixtures),
        race_action_id=load_run.race_action_id,
    )
    webhook = LocustRunResult(return_code=1, metrics=None, output="not started")
    race_result = LocustRunResult(return_code=1, metrics=None, output="not started")
    failures_extra: list[str] = []
    try:
        with tempfile.TemporaryDirectory(prefix="rsa-load-") as temp_dir:
            temp_path = Path(temp_dir)
            fixtures_path = temp_path / "fixtures.json"
            write_fixtures_file(load_run, fixtures_path)
            webhook = run_locust(
                user_class="WebhookUser",
                users=options.users,
                spawn_rate=options.spawn_rate,
                run_time_seconds=options.duration_seconds,
                host=settings.load_base_url,
                extra_env={"LOAD_FIXTURES_PATH": str(fixtures_path)},
                csv_prefix=temp_path / "webhook",
                log_path=temp_path / "webhook.log",
            )
            race_result = run_locust(
                user_class="ApprovalRaceUser",
                users=2,
                spawn_rate=2.0,
                run_time_seconds=RACE_RUN_TIME_SECONDS,
                host=settings.load_base_url,
                extra_env={
                    "LOAD_FIXTURES_PATH": str(fixtures_path),
                    "LOAD_RACE_ACTION_ID": load_run.race_action_id,
                },
                csv_prefix=temp_path / "race",
                log_path=temp_path / "race.log",
            )
        (
            action_health,
            accounting,
            race,
            leaks,
            ledger,
            health,
        ) = asyncio.run(_collect_after_load(settings, load_run, before))
        invariants, failures = _build_invariants(
            settings=settings,
            webhook=webhook,
            race_result=race_result,
            accounting=accounting,
            action_health=action_health,
            race=race,
            leaks=leaks,
            ledger=ledger,
            health=health,
        )
        failures = tuple(dict.fromkeys(failures + tuple(failures_extra)))
        report = LoadReportData(
            generated_at=datetime.now(UTC),
            base_url=settings.load_base_url,
            users=options.users,
            spawn_rate=options.spawn_rate,
            duration_seconds=options.duration_seconds,
            reproduction_command=(
                "python -m load.run "
                f"--users {options.users} "
                f"--spawn-rate {options.spawn_rate:g} "
                f"--duration-seconds {options.duration_seconds}"
            ),
            webhook_metrics=webhook.metrics,
            race_metrics=race_result.metrics,
            accounting=accounting,
            action_health=action_health,
            race=race,
            leaks=leaks,
            ledger=ledger,
            health=health,
            invariants=invariants,
            failures=failures,
        )
        content = render_report(report)
        options.report_path.parent.mkdir(parents=True, exist_ok=True)
        options.report_path.write_text(content, encoding="utf-8")
        exit_code = 0 if not failures else 1
        logger.info(
            "load.complete",
            exit_code=exit_code,
            requests=webhook.metrics.request_count if webhook.metrics else 0,
            failures=len(failures),
            report=str(options.report_path),
        )
        return exit_code
    finally:
        try:
            asyncio.run(cleanup_load_fixtures(settings, load_run))
            logger.info("load.fixtures_cleaned", run_id=load_run.run_id)
        except Exception as error:  # noqa: BLE001 - cleanup attempt is logged
            logger.error(
                "load.fixture_cleanup_failed",
                run_id=load_run.run_id,
                error_type=type(error).__name__,
            )


if __name__ == "__main__":
    raise SystemExit(main())
