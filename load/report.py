"""Load test report rendering (LOD-1, FR-21, SPEC Section 17)."""

from dataclasses import dataclass
from datetime import datetime

from load.invariants import (
    ActionHealth,
    EventAccounting,
    HealthCheck,
    InvariantResult,
    LeakScan,
    LedgerScan,
    RaceScan,
)


@dataclass(frozen=True)
class LocustMetrics:
    """Aggregated Locust statistics for one run."""

    request_count: int
    failure_count: int
    error_rate: float
    requests_per_second: float
    average_ms: float
    median_ms: float
    p95_ms: float
    p99_ms: float
    maximum_ms: float


@dataclass(frozen=True)
class LoadReportData:
    """All measured evidence needed for the committed load report."""

    generated_at: datetime
    base_url: str
    users: int
    spawn_rate: float
    duration_seconds: int
    reproduction_command: str
    webhook_metrics: LocustMetrics | None
    race_metrics: LocustMetrics | None
    accounting: EventAccounting
    action_health: ActionHealth
    race: RaceScan
    leaks: LeakScan
    ledger: LedgerScan
    health: HealthCheck
    invariants: tuple[InvariantResult, ...]
    failures: tuple[str, ...]


def _format_metrics(metrics: LocustMetrics | None) -> list[str]:
    """Format Locust throughput and latency lines for one run."""
    if metrics is None:
        return ["- Metrics unavailable: the Locust run produced no statistics."]
    return [
        f"- Requests: {metrics.request_count}",
        f"- Failures: {metrics.failure_count}",
        f"- Error rate: {metrics.error_rate * 100:.2f}%",
        f"- Throughput: {metrics.requests_per_second:.2f} requests/s",
        f"- Latency p50: {metrics.median_ms:.1f} ms",
        f"- Latency p95: {metrics.p95_ms:.1f} ms",
        f"- Latency p99: {metrics.p99_ms:.1f} ms",
        f"- Latency average: {metrics.average_ms:.1f} ms",
        f"- Latency max: {metrics.maximum_ms:.1f} ms",
    ]


def render_report(data: LoadReportData) -> str:
    """Render the deterministic markdown load test report."""
    request_count = (
        0 if data.webhook_metrics is None else data.webhook_metrics.request_count
    )
    duplicate_rate = (
        max(0, request_count - data.accounting.total_events) / request_count
        if request_count
        else 0.0
    )
    out_of_order_rate = (
        data.accounting.late_arrivals / request_count if request_count else 0.0
    )
    lines = [
        "# Load Test Report",
        "",
        "| Field | Value |",
        "|---|---|",
        f"| Generated at | {data.generated_at.isoformat()} |",
        f"| Target service | {data.base_url} |",
        f"| Concurrent users | {data.users} |",
        f"| Spawn rate | {data.spawn_rate:g} users/s |",
        f"| Duration | {data.duration_seconds} s |",
        f"| Reproduction command | `{data.reproduction_command}` |",
        "",
        "## Webhook load",
        "",
    ]
    lines += _format_metrics(data.webhook_metrics)
    lines += [
        "",
        "## Approval race",
        "",
        "- Two approver sessions logged in and posted the approval for the same pending refund simultaneously through `/api/v1/approvals/{id}/approve`.",
    ]
    lines += _format_metrics(data.race_metrics)
    lines += [
        f"- Winning approval rows: {data.race.approvals_count}",
        f"- `approval_decided` audit rows: {data.race.approval_decided_audits}",
        f"- `approval_attempt_conflict` audit rows: {data.race.conflict_audits}",
        f"- `refund_execute` outbox jobs: {data.race.refund_execute_jobs}",
        f"- Race action final status: {data.race.action_status}",
        "",
        "## Invariants",
        "",
        "| Invariant | Result | Detail |",
        "|---|---|---|",
    ]
    for invariant in data.invariants:
        lines.append(
            f"| {invariant.name} | {'PASS' if invariant.passed else 'FAIL'} | "
            f"{invariant.detail.replace('|', '/')} |"
        )
    lines += [
        "",
        "## Load mix and event accounting",
        "",
        f"- Unique events delivered: {data.accounting.total_events}",
        f"- Events finalized as processed: {data.accounting.processed}",
        f"- Events finalized as duplicate: {data.accounting.duplicate}",
        f"- Events still received: {data.accounting.received}",
        f"- Events with decision rows: {data.accounting.decisions}",
        f"- Events missing decisions: {data.accounting.missing_decisions}",
        f"- Events with extra decisions: {data.accounting.duplicate_decision_events}",
        f"- Late out-of-order arrivals: {data.accounting.late_arrivals}",
        f"- Duplicate deliveries: {max(0, request_count - data.accounting.total_events)} "
        f"({duplicate_rate * 100:.1f}% of requests, target 20.0%)",
        f"- Late out-of-order arrivals: {data.accounting.late_arrivals} "
        f"({out_of_order_rate * 100:.1f}% of requests, target 10.0%)",
        f"- Action requests created: {data.action_health.total_actions}",
        f"- Action outcomes: {data.action_health.by_status}",
        f"- Quiescence wait: {data.action_health.waited_seconds} s",
        "",
        "## Provider ledger and cross tenant scan",
        "",
        f"- Action orders checked against provider ledger: {data.ledger.orders_checked}",
        f"- Succeeded actions: {data.ledger.succeeded_actions}",
        f"- Non-success actions: {data.ledger.non_success_actions}",
        f"- Provider ledger records observed: {data.ledger.ledger_records}",
        f"- Replies scanned for foreign content: {data.leaks.replies_scanned}",
    ]
    if data.ledger.findings:
        for finding in data.ledger.findings:
            lines.append(f"- Ledger finding: {finding}")
    if data.leaks.findings:
        for finding in data.leaks.findings:
            lines.append(f"- Leak finding: {finding}")
    lines += [
        "",
        "## Database health (ED-34)",
        "",
        "| Metric | Value |",
        "|---|---|",
        f"| Pending plus claimed outbox rows | {data.health.pending_outbox_depth} |",
        f"| Oldest pending outbox age (seconds) | {data.health.oldest_pending_seconds} |",
        f"| Dead tuples outbox | {data.health.dead_tuples.get('outbox', 0)} |",
        f"| Dead tuples events | {data.health.dead_tuples.get('events', 0)} |",
        f"| Dead tuples kpi_messages | {data.health.dead_tuples.get('kpi_messages', 0)} |",
        f"| WAL growth (bytes) | {data.health.wal_growth_bytes} |",
        f"| Database growth (bytes) | {data.health.database_growth_bytes} |",
        "",
        "## Failures",
        "",
    ]
    if data.failures:
        for failure in data.failures:
            lines.append(f"- {failure}")
    else:
        lines.append(
            "- None. Every invariant passed with zero leaks and zero double refunds."
        )
    lines += [
        "",
        "## Method and reproduction",
        "",
        f"```bash\n{data.reproduction_command}\n```",
        "",
        "- `load/locustfile.py` runs the fifty webhook users with a target mix of 20 percent exact duplicate redeliveries and 10 percent late out-of-order sequences (realized shares are measured above), plus the two approver race against the real staff API.",
        "- Out-of-order load events reuse the last processed seq with an older sent_at so the FR-03 late arrival path runs and neither the seq reset nor the 30 second gap hold distorts the normal path reply budget. The gap hold and window lapse are verified by the integration ordering tests.",
        "- The runner provisions run scoped synthetic orders directly in the datastore before Locust starts and removes them after the report (ED-44 pattern), so repeated runs stay isolated from the seed.",
        "- The provider mock is the unmodified bundled mock, so its random 429, 500 and slow responses exercise the real retry and reconciliation path.",
        "- Invariants read the database and the mock provider ledger over HTTP after the worker drains. No invariant is inferred from Locust client statistics alone.",
        "",
    ]
    return "\n".join(lines)
