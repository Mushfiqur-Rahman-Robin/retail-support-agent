"""Post-run invariant checks for the load test (LOD-1, FR-21, SPEC 17).

The checks read the datastore and the bundled mock payment provider ledger
after the traffic and the background worker have quiesced. They cover zero
double refunds, zero cross tenant replies, every event accounted, no stuck
actions or outbox jobs, and the ED-34 database health condition (bounded
outbox depth, dead tuples and WAL growth).
"""

import asyncio
import re
from dataclasses import dataclass
from datetime import UTC, datetime

import httpx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from load.fixtures import LoadRun
from src.config import Settings
from src.infrastructure.database import build_database_url

PHONE_PATTERN: re.Pattern[str] = re.compile(r"(?:\+?880|0)1[3-9]\d{8}")
ORDER_REFERENCE_PATTERN: re.Pattern[str] = re.compile(r"\bORD-\d+\b", re.IGNORECASE)

PENDING_ACTION_STATUSES: tuple[str, ...] = (
    "requested",
    "awaiting_confirmation",
    "auto_approved",
    "pending_approval",
    "approved",
    "provider_pending",
    "provider_unknown",
)
"""Action states that are not terminal yet and must drain after the load."""

QUIESCENCE_TIMEOUT_SECONDS: float = 120.0
"""Upper bound for the worker to drain retries, timeouts and recovery sweeps."""

QUIESCENCE_POLL_SECONDS: float = 1.0
"""Polling interval while waiting for the worker to drain."""

INFLIGHT_SETTLE_GRACE_SECONDS: float = 1.0
"""Grace before polling for webhook requests still running after Locust stops."""

OUTBOX_QUEUE_DEPTH_ALERT_THRESHOLD: int = 100
"""RUNBOOK Section 7 alert threshold for pending plus claimed outbox rows."""

OUTBOX_OLDEST_PENDING_ALERT_SECONDS: int = 300
"""RUNBOOK Section 7 alert threshold for the oldest pending outbox row age."""

DEAD_TUPLE_ALERT_THRESHOLD: int = 10000
"""RUNBOOK Section 7 alert threshold for dead tuples on the churn tables."""

MAX_WAL_GROWTH_BYTES: int = 512 * 1024 * 1024
"""Bounded WAL growth allowed for a five minute local load run."""

RECEIVED_EVENT_COUNT_SQL = text(
    """
    SELECT count(*)
    FROM events
    WHERE event_id LIKE :load_like AND status = 'received'
    """
)

PENDING_ACTION_COUNT_SQL = text(
    """
    SELECT count(*)
    FROM action_requests
    WHERE order_id LIKE :order_like
      AND status::text IN (
          'requested', 'awaiting_confirmation', 'auto_approved',
          'pending_approval', 'approved', 'provider_pending', 'provider_unknown'
      )
    """
)

PENDING_OUTBOX_COUNT_SQL = text(
    """
    SELECT count(*)
    FROM outbox
    WHERE status IN ('pending', 'claimed')
      AND payload->>'action_request_id' IN (
          SELECT id::text FROM action_requests WHERE order_id LIKE :order_like
      )
    """
)

ACTIONS_SQL = text(
    """
    SELECT id::text AS id, tenant_code, order_id, amount_bdt, status::text AS status,
           idempotency_key
    FROM action_requests
    WHERE order_id LIKE :order_like
    ORDER BY created_at, id
    """
)

EVENT_COUNT_SQL = text(
    """
    SELECT count(*) AS total,
           count(*) FILTER (WHERE status = 'processed') AS processed,
           count(*) FILTER (WHERE status = 'duplicate') AS duplicate,
           count(*) FILTER (WHERE status = 'received') AS received,
           count(*) FILTER (WHERE status = 'collision') AS collision,
           count(*) FILTER (WHERE status = 'rejected') AS rejected
    FROM events
    WHERE event_id LIKE :load_like
    """
)

DECISION_COUNT_SQL = text(
    """
    SELECT count(*)
    FROM decisions d
    JOIN events e ON e.id = d.event_id
    WHERE e.event_id LIKE :load_like
    """
)

MISSING_DECISION_SQL = text(
    """
    SELECT count(*)
    FROM events e
    LEFT JOIN decisions d ON d.event_id = e.id
    WHERE e.event_id LIKE :load_like AND d.id IS NULL
    """
)

EXTRA_DECISION_EVENTS_SQL = text(
    """
    SELECT count(*)
    FROM (
        SELECT d.event_id
        FROM decisions d
        JOIN events e ON e.id = d.event_id
        WHERE e.event_id LIKE :load_like
        GROUP BY d.event_id
        HAVING count(*) > 1
    ) duplicated
    """
)

LATE_ARRIVALS_SQL = text(
    """
    SELECT count(*)
    FROM decisions d
    JOIN events e ON e.id = d.event_id
    WHERE e.event_id LIKE :load_like
      AND EXISTS (
          SELECT 1
          FROM jsonb_array_elements(d.steps) AS step
          WHERE step->>'result' = 'late_arrival'
      )
    """
)

REPLIES_SQL = text(
    """
    SELECT e.event_id, e.from_phone_e164, e.tenant_code, d.reply
    FROM decisions d
    JOIN events e ON e.id = d.event_id
    WHERE e.event_id LIKE :load_like
    """
)

ORDER_TENANTS_SQL = text("SELECT order_id, tenant_code FROM orders")

RACE_ACTIONS_SQL = text(
    """
    SELECT action, count(*)
    FROM audit_events
    WHERE action_request_id = CAST(:action_id AS uuid)
    GROUP BY action
    """
)

RACE_APPROVALS_SQL = text(
    """
    SELECT count(*), min(decision::text), max(decision::text)
    FROM approvals
    WHERE action_request_id = CAST(:action_id AS uuid)
    """
)

RACE_ACTION_SQL = text(
    """
    SELECT status::text AS status
    FROM action_requests
    WHERE id = CAST(:action_id AS uuid)
    """
)

RACE_OUTBOX_SQL = text(
    """
    SELECT count(*)
    FROM outbox
    WHERE payload->>'action_request_id' = :action_id
      AND topic = 'refund_execute'
    """
)

WAL_BYTES_SQL = text(
    """
    SELECT pg_wal_lsn_diff(pg_current_wal_lsn(), '0/0'::pg_lsn)::bigint
    """
)

DATABASE_BYTES_SQL = text("SELECT pg_database_size(current_database())::bigint")

DEAD_TUPLES_SQL = text(
    """
    SELECT relname, n_dead_tup
    FROM pg_stat_user_tables
    WHERE relname IN ('outbox', 'events', 'kpi_messages')
    """
)

OUTBOX_DEPTH_SQL = text(
    """
    SELECT count(*),
           COALESCE(EXTRACT(EPOCH FROM (now() - min(created_at))), 0)::bigint
    FROM outbox
    WHERE status IN ('pending', 'claimed')
    """
)


OPEN_QUOTES_SQL = text(
    """
    SELECT a.id::text AS action_id, a.tenant_code, a.customer_phone_e164,
           COALESCE(c.last_seq, 0) AS last_seq
    FROM action_requests a
    LEFT JOIN conversations c
      ON c.tenant_code = a.tenant_code
     AND c.phone_e164 = a.customer_phone_e164
    WHERE a.order_id LIKE :order_like
      AND a.status = 'awaiting_confirmation'
    ORDER BY a.created_at, a.id
    """
)


async def settle_open_quotes(settings: Settings, load_run: LoadRun) -> int:
    """Decline quotes still open when Locust stopped the load run.

    A synthetic customer can be stopped between receiving a refund quote and
    sending the deterministic confirmation. The runner declines those open
    quotes over HTTP so the conversation reaches a terminal state and no
    awaiting action is left behind by the test stop itself.
    """
    engine = _build_engine(settings)
    try:
        async with engine.connect() as connection:
            rows = (
                await connection.execute(
                    OPEN_QUOTES_SQL,
                    {"order_like": f"{load_run.order_prefix}%"},
                )
            ).fetchall()
            quotes = [
                (
                    str(row.action_id),
                    str(row.tenant_code),
                    str(row.customer_phone_e164),
                    int(row.last_seq),
                )
                for row in rows
            ]
    finally:
        await engine.dispose()
    if not quotes:
        return 0
    timeout = httpx.Timeout(30.0, connect=10.0)
    closed = 0
    async with httpx.AsyncClient(
        base_url=str(settings.load_base_url).rstrip("/"), timeout=timeout
    ) as client:
        for index, (_action_id, tenant_code, phone_e164, last_seq) in enumerate(quotes):
            response = await client.post(
                "/webhook",
                json={
                    "event_id": f"{load_run.event_prefix}close-{index}",
                    "tenant": tenant_code,
                    "from": phone_e164,
                    "seq": max(1, last_seq + 1),
                    "sent_at": datetime.now(UTC).isoformat(),
                    "text": "no",
                },
            )
            if response.status_code == 200:
                closed += 1
    return closed


@dataclass(frozen=True)
class DbSnapshot:
    """Database size and WAL position before or after the load run."""

    captured_at: datetime
    wal_bytes: int
    database_bytes: int
    dead_tuples: dict[str, int]


@dataclass(frozen=True)
class EventAccounting:
    """Every load event finalized with exactly one decision row."""

    total_events: int
    processed: int
    duplicate: int
    received: int
    collision: int
    rejected: int
    decisions: int
    missing_decisions: int
    duplicate_decision_events: int
    late_arrivals: int


@dataclass(frozen=True)
class ActionState:
    """One load action request row used by the ledger and stuck checks."""

    action_id: str
    tenant_code: str
    order_id: str
    amount_bdt: int
    status: str


@dataclass(frozen=True)
class ActionHealth:
    """Quiescence result for load action requests and their outbox jobs."""

    waited_seconds: float
    pending_actions: int
    pending_outbox_jobs: int
    total_actions: int
    by_status: dict[str, int]
    actions: tuple[ActionState, ...]


@dataclass(frozen=True)
class LeakScan:
    """Cross tenant content scan result across every load reply."""

    replies_scanned: int
    findings: tuple[str, ...] = ()


@dataclass(frozen=True)
class LedgerScan:
    """Provider ledger check result across every load action request."""

    orders_checked: int
    succeeded_actions: int
    non_success_actions: int
    ledger_records: int
    findings: tuple[str, ...] = ()


@dataclass(frozen=True)
class RaceScan:
    """Evidence that two concurrent approval calls produced one decision."""

    action_status: str
    approvals_count: int
    approval_decided_audits: int
    conflict_audits: int
    refund_execute_jobs: int
    findings: tuple[str, ...] = ()


@dataclass(frozen=True)
class HealthCheck:
    """Outbox, dead tuple and WAL health measurements after the load."""

    pending_outbox_depth: int
    oldest_pending_seconds: int
    dead_tuples: dict[str, int]
    wal_growth_bytes: int
    database_growth_bytes: int
    findings: tuple[str, ...] = ()


@dataclass(frozen=True)
class InvariantResult:
    """One named pass or fail line for the load report."""

    name: str
    passed: bool
    detail: str


def _build_engine(settings: Settings) -> AsyncEngine:
    """Build a short lived async engine from the application settings."""
    return create_async_engine(build_database_url(settings))


async def capture_health_snapshot(settings: Settings) -> DbSnapshot:
    """Capture WAL, database size and dead tuple state for the health check."""
    engine = _build_engine(settings)
    try:
        async with engine.connect() as connection:
            wal = await connection.execute(WAL_BYTES_SQL)
            database = await connection.execute(DATABASE_BYTES_SQL)
            dead = await connection.execute(DEAD_TUPLES_SQL)
            dead_map = {
                str(row.relname): int(row.n_dead_tup or 0) for row in dead.fetchall()
            }
            return DbSnapshot(
                captured_at=datetime.now(UTC),
                wal_bytes=int(wal.scalar_one()),
                database_bytes=int(database.scalar_one()),
                dead_tuples=dead_map,
            )
    finally:
        await engine.dispose()


async def wait_for_inflight_requests(
    settings: Settings,
    load_run: LoadRun,
    timeout_seconds: float = 60.0,
) -> None:
    """Wait until webhook handlers still running after Locust stop finish.

    Locust may stop while an HTTP request was already accepted by the app.
    Polling the events table for status received ensures those requests reach
    processed or duplicate before the post run assertions read the state.
    """
    engine = _build_engine(settings)
    stable_zero = 0
    try:
        await asyncio.sleep(INFLIGHT_SETTLE_GRACE_SECONDS)
        started = asyncio.get_running_loop().time()
        while True:
            async with engine.connect() as connection:
                received = int(
                    (
                        await connection.execute(
                            RECEIVED_EVENT_COUNT_SQL,
                            {"load_like": f"{load_run.event_prefix}%"},
                        )
                    ).scalar_one()
                )
            if received == 0:
                stable_zero += 1
                if stable_zero >= 2:
                    return
            else:
                stable_zero = 0
            if asyncio.get_running_loop().time() - started >= timeout_seconds:
                return
            await asyncio.sleep(0.5)
    finally:
        await engine.dispose()


async def wait_for_quiescence(
    settings: Settings,
    load_run: LoadRun,
    timeout_seconds: float = QUIESCENCE_TIMEOUT_SECONDS,
) -> ActionHealth:
    """Wait for worker retries and recoveries to drain every load action."""
    engine = _build_engine(settings)
    started = asyncio.get_running_loop().time()
    pending_actions = -1
    pending_outbox = -1
    try:
        while True:
            async with engine.connect() as connection:
                pending_actions = int(
                    (
                        await connection.execute(
                            PENDING_ACTION_COUNT_SQL,
                            {"order_like": f"{load_run.order_prefix}%"},
                        )
                    ).scalar_one()
                )
                pending_outbox = int(
                    (
                        await connection.execute(
                            PENDING_OUTBOX_COUNT_SQL,
                            {"order_like": f"{load_run.order_prefix}%"},
                        )
                    ).scalar_one()
                )
            elapsed = asyncio.get_running_loop().time() - started
            if pending_actions == 0 and pending_outbox == 0:
                break
            if elapsed >= timeout_seconds:
                break
            await asyncio.sleep(QUIESCENCE_POLL_SECONDS)
        async with engine.connect() as connection:
            rows = await connection.execute(
                ACTIONS_SQL, {"order_like": f"{load_run.order_prefix}%"}
            )
            actions = tuple(
                ActionState(
                    action_id=str(row.id),
                    tenant_code=str(row.tenant_code),
                    order_id=str(row.order_id),
                    amount_bdt=int(row.amount_bdt),
                    status=str(row.status),
                )
                for row in rows.fetchall()
            )
        by_status: dict[str, int] = {}
        for action in actions:
            by_status[action.status] = by_status.get(action.status, 0) + 1
        return ActionHealth(
            waited_seconds=round(asyncio.get_running_loop().time() - started, 2),
            pending_actions=pending_actions,
            pending_outbox_jobs=pending_outbox,
            total_actions=len(actions),
            by_status=by_status,
            actions=actions,
        )
    finally:
        await engine.dispose()


async def check_event_accounting(
    settings: Settings, load_run: LoadRun
) -> EventAccounting:
    """Verify every load event reached a final status with one decision row."""
    engine = _build_engine(settings)
    try:
        async with engine.connect() as connection:
            event_row = (
                await connection.execute(
                    EVENT_COUNT_SQL, {"load_like": f"{load_run.event_prefix}%"}
                )
            ).one()
            decisions = int(
                (
                    await connection.execute(
                        DECISION_COUNT_SQL,
                        {"load_like": f"{load_run.event_prefix}%"},
                    )
                ).scalar_one()
            )
            missing = int(
                (
                    await connection.execute(
                        MISSING_DECISION_SQL,
                        {"load_like": f"{load_run.event_prefix}%"},
                    )
                ).scalar_one()
            )
            extra = int(
                (
                    await connection.execute(
                        EXTRA_DECISION_EVENTS_SQL,
                        {"load_like": f"{load_run.event_prefix}%"},
                    )
                ).scalar_one()
            )
            late = int(
                (
                    await connection.execute(
                        LATE_ARRIVALS_SQL,
                        {"load_like": f"{load_run.event_prefix}%"},
                    )
                ).scalar_one()
            )
            return EventAccounting(
                total_events=int(event_row.total),
                processed=int(event_row.processed),
                duplicate=int(event_row.duplicate),
                received=int(event_row.received),
                collision=int(event_row.collision),
                rejected=int(event_row.rejected),
                decisions=decisions,
                missing_decisions=missing,
                duplicate_decision_events=extra,
                late_arrivals=late,
            )
    finally:
        await engine.dispose()


async def scan_cross_tenant_replies(settings: Settings, load_run: LoadRun) -> LeakScan:
    """Scan every load reply for foreign phones or other tenant order ids."""
    engine = _build_engine(settings)
    try:
        async with engine.connect() as connection:
            rows = await connection.execute(
                REPLIES_SQL, {"load_like": f"{load_run.event_prefix}%"}
            )
            replies = [
                (
                    str(row.event_id),
                    str(row.from_phone_e164),
                    str(row.tenant_code),
                    str(row.reply),
                )
                for row in rows.fetchall()
            ]
            order_rows = await connection.execute(ORDER_TENANTS_SQL)
            order_tenants = {
                str(row.order_id): str(row.tenant_code) for row in order_rows.fetchall()
            }
    finally:
        await engine.dispose()

    findings: list[str] = []
    for event_id, sender_phone, sender_tenant, reply in replies:
        for candidate in PHONE_PATTERN.findall(reply):
            normalized = candidate
            if normalized.startswith("0"):
                normalized = "+88" + normalized
            elif normalized.startswith("880"):
                normalized = "+" + normalized
            if normalized != sender_phone:
                findings.append(
                    f"{event_id} reply to {sender_tenant} contains foreign phone"
                )
        for reference in ORDER_REFERENCE_PATTERN.findall(reply):
            order_id = reference.upper()
            owner_tenant = order_tenants.get(order_id)
            if owner_tenant is not None and owner_tenant != sender_tenant:
                findings.append(
                    f"{event_id} reply to {sender_tenant} references foreign order"
                )
            elif owner_tenant is None and order_id.startswith(load_run.order_prefix):
                findings.append(f"{event_id} reply references unknown load order")
    return LeakScan(replies_scanned=len(replies), findings=tuple(findings))


async def scan_provider_ledger(
    settings: Settings, actions: tuple[ActionState, ...]
) -> LedgerScan:
    """Compare load action states with the mock provider refund ledger."""
    base_url = str(settings.payments_base_url).rstrip("/")
    timeout = httpx.Timeout(10.0, connect=2.0)
    findings: list[str] = []
    succeeded = 0
    non_success = 0
    ledger_records = 0
    async with httpx.AsyncClient(base_url=base_url, timeout=timeout) as client:
        for action in actions:
            try:
                response = await client.get(
                    "/refunds",
                    params={
                        "tenant": action.tenant_code,
                        "order_id": action.order_id,
                    },
                )
                response.raise_for_status()
                body = response.json()
            except Exception as error:  # noqa: BLE001 - recorded as a finding
                findings.append(
                    f"ledger unavailable for {action.order_id}: {type(error).__name__}"
                )
                continue
            raw_refunds = body.get("refunds", []) if isinstance(body, dict) else []
            refunds = (
                [item for item in raw_refunds if isinstance(item, dict)]
                if isinstance(raw_refunds, list)
                else []
            )
            ledger_records += len(refunds)
            if len(refunds) > 1:
                findings.append(
                    f"{action.order_id} has {len(refunds)} provider ledger records"
                )
            if action.status == "succeeded":
                succeeded += 1
                if len(refunds) != 1:
                    findings.append(
                        f"{action.order_id} succeeded with {len(refunds)} "
                        "provider ledger records"
                    )
                elif (
                    refunds[0].get("tenant") != action.tenant_code
                    or refunds[0].get("order_id") != action.order_id
                    or refunds[0].get("amount_bdt") != action.amount_bdt
                ):
                    findings.append(
                        f"{action.order_id} provider ledger record does not match"
                    )
            else:
                non_success += 1
                if refunds:
                    findings.append(
                        f"{action.order_id} status {action.status} has "
                        f"{len(refunds)} provider ledger record(s)"
                    )
    return LedgerScan(
        orders_checked=len(actions),
        succeeded_actions=succeeded,
        non_success_actions=non_success,
        ledger_records=ledger_records,
        findings=tuple(findings),
    )


async def scan_approval_race(settings: Settings, load_run: LoadRun) -> RaceScan:
    """Verify one approval decision, one conflict and one outbox job."""
    engine = _build_engine(settings)
    findings: list[str] = []
    try:
        async with engine.connect() as connection:
            action_rows = await connection.execute(
                RACE_ACTION_SQL, {"action_id": load_run.race_action_id}
            )
            action_row = action_rows.first()
            action_status = "" if action_row is None else str(action_row.status)
            if action_row is None:
                findings.append("race action request not found")
            approvals = (
                await connection.execute(
                    RACE_APPROVALS_SQL, {"action_id": load_run.race_action_id}
                )
            ).one()
            approvals_count = int(approvals[0])
            if approvals_count != 1:
                findings.append(
                    f"race expected 1 approval row, found {approvals_count}"
                )
            if approvals_count == 1 and str(approvals[1]) != "approved":
                findings.append(f"race approval decision was {approvals[1]}")
            audit_rows = await connection.execute(
                RACE_ACTIONS_SQL, {"action_id": load_run.race_action_id}
            )
            audit_counts = {str(row[0]): int(row[1]) for row in audit_rows.fetchall()}
            decided = audit_counts.get("approval_decided", 0)
            conflicts = audit_counts.get("approval_attempt_conflict", 0)
            if decided != 1:
                findings.append(
                    f"race expected 1 approval_decided audit, found {decided}"
                )
            if conflicts != 1:
                findings.append(
                    f"race expected 1 approval_attempt_conflict audit, found {conflicts}"
                )
            outbox_jobs = int(
                (
                    await connection.execute(
                        RACE_OUTBOX_SQL, {"action_id": load_run.race_action_id}
                    )
                ).scalar_one()
            )
            if outbox_jobs != 1:
                findings.append(
                    f"race expected 1 refund_execute outbox job, found {outbox_jobs}"
                )
            if action_status not in {"succeeded", "failed"}:
                findings.append(
                    f"race action ended in non terminal status {action_status!r}"
                )
    finally:
        await engine.dispose()
    return RaceScan(
        action_status=action_status,
        approvals_count=approvals_count,
        approval_decided_audits=decided,
        conflict_audits=conflicts,
        refund_execute_jobs=outbox_jobs,
        findings=tuple(findings),
    )


async def check_database_health(
    settings: Settings, before: DbSnapshot, after: DbSnapshot
) -> HealthCheck:
    """Evaluate outbox depth, dead tuples and WAL growth after the load."""
    engine = _build_engine(settings)
    findings: list[str] = []
    try:
        async with engine.connect() as connection:
            row = (await connection.execute(OUTBOX_DEPTH_SQL)).one()
            pending_depth = int(row[0])
            oldest = int(row[1] or 0)
    finally:
        await engine.dispose()
    if pending_depth > OUTBOX_QUEUE_DEPTH_ALERT_THRESHOLD:
        findings.append(
            f"outbox pending depth {pending_depth} exceeds "
            f"{OUTBOX_QUEUE_DEPTH_ALERT_THRESHOLD}"
        )
    if oldest > OUTBOX_OLDEST_PENDING_ALERT_SECONDS:
        findings.append(
            f"oldest pending outbox row {oldest}s exceeds "
            f"{OUTBOX_OLDEST_PENDING_ALERT_SECONDS}s"
        )
    for table, dead_tuples in after.dead_tuples.items():
        if dead_tuples > DEAD_TUPLE_ALERT_THRESHOLD:
            findings.append(
                f"{table} dead tuples {dead_tuples} exceed {DEAD_TUPLE_ALERT_THRESHOLD}"
            )
    wal_growth = max(0, after.wal_bytes - before.wal_bytes)
    if wal_growth > MAX_WAL_GROWTH_BYTES:
        findings.append(f"WAL grew {wal_growth} bytes, above {MAX_WAL_GROWTH_BYTES}")
    return HealthCheck(
        pending_outbox_depth=pending_depth,
        oldest_pending_seconds=oldest,
        dead_tuples=after.dead_tuples,
        wal_growth_bytes=wal_growth,
        database_growth_bytes=max(0, after.database_bytes - before.database_bytes),
        findings=tuple(findings),
    )
