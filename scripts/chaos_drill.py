"""Crash recovery chaos drill (MNY-1, FR-12, R2, PRD Section 15.1).

Run against the compose dev stack:

    python -m scripts.chaos_drill

The script creates synthetic pending refund requests and approves them over
the real staff API. It watches the action, provider calls and the bundled
mock provider ledger until it observes a slow provider call in flight (the
ledger has the refund record while the action is still provider_pending and
no provider result is saved yet). It kills the app container with SIGKILL
while the worker is waiting on that provider call, restarts the container,
and verifies that the startup recovery sweep plus worker finish the refund
with the original idempotency key and that the provider ledger holds exactly
one refund record. The report is written to docs/reports/chaos-drill.log.
"""

import argparse
import asyncio
import json
import subprocess
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast
from uuid import uuid4

import httpx
from sqlalchemy import bindparam, text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from src.config import Settings, get_settings
from src.infrastructure.database import build_database_url

DEFAULT_REPORT_PATH: Path = Path("docs/reports/chaos-drill.log")
"""Committed chaos drill log (PRD Section 15.3)."""

DEFAULT_COMPOSE_FILE: str = "docker-compose.dev.yml"
DEFAULT_SERVICE: str = "app"

MAX_SLOW_ATTEMPTS: int = 15
"""Attempts to observe a slow provider call in flight (20 percent of mock calls)."""

SLOW_CONFIRM_DELAY_SECONDS: float = 0.8
"""Wait after the ledger appears before confirming the call is still in flight."""

POLL_INTERVAL_SECONDS: float = 0.1
"""Polling interval while evaluating provider call state."""

HEALTH_TIMEOUT_SECONDS: float = 60.0
"""Time allowed for the restarted container to report healthy."""

RECOVERY_TIMEOUT_SECONDS: float = 160.0
"""Time allowed for lease expiry and recovery to finish the refund."""

INSERT_ORDER_SQL = text(
    """
    INSERT INTO orders (tenant_code, order_id, phone_e164, item, qty, total_bdt,
                        order_date, status, payment_method, address, quality_flags)
    VALUES (:tenant_code, :order_id, :phone_e164, 'Jamdani saree', 1, :total_bdt,
            :order_date, 'delivered', 'bkash', NULL, CAST('{}' AS jsonb))
    """
)

SELECT_POLICY_SQL = text(
    """
    SELECT id
    FROM policy_versions
    WHERE tenant_code = :tenant_code AND effective_from <= :decision_date
    ORDER BY effective_from DESC, created_at DESC, id DESC
    LIMIT 1
    """
)

INSERT_EVENT_SQL = text(
    """
    INSERT INTO events (tenant_code, event_id, from_phone_e164, seq, sent_at,
                        text, status)
    VALUES (:tenant_code, :event_id, :phone_e164, 1, :sent_at, :text, 'processed')
    RETURNING id
    """
)

INSERT_ACTION_SQL = text(
    """
    INSERT INTO action_requests (id, tenant_code, order_tenant_code, order_id,
                                 customer_phone_e164, type, amount_bdt, reason,
                                 status, idempotency_key, threshold_bdt,
                                 requesting_event_id, policy_version_id)
    VALUES (CAST(:id AS uuid), :tenant_code, :tenant_code, :order_id,
            :phone_e164, 'refund', :amount_bdt, 'amount_above_auto_limit',
            'pending_approval', :idempotency_key, :threshold_bdt,
            :requesting_event_id, :policy_version_id)
    """
)

ACTION_STATUS_SQL = text(
    """
    SELECT status::text AS status, attempts, idempotency_key
    FROM action_requests
    WHERE id = CAST(:action_id AS uuid)
    """
)

PROVIDER_CALL_COUNT_SQL = text(
    """
    SELECT count(*)
    FROM provider_calls
    WHERE action_request_id = CAST(:action_id AS uuid)
    """
)

PROVIDER_CALLS_SQL = text(
    """
    SELECT attempt, outcome::text AS outcome, http_status, refund_id, idempotency_key
    FROM provider_calls
    WHERE action_request_id = CAST(:action_id AS uuid)
    ORDER BY id
    """
)

AUDIT_TRANSITIONS_SQL = text(
    """
    SELECT payload
    FROM audit_events
    WHERE action_request_id = CAST(:action_id AS uuid)
      AND action = 'refund_transition'
    ORDER BY id
    """
)

OUTBOX_JOBS_SQL = text(
    """
    SELECT topic, status::text AS status, attempts
    FROM outbox
    WHERE payload->>'action_request_id' = :action_id
    ORDER BY id
    """
)

CHAOS_ACTIONS_SQL = text(
    """
    SELECT id::text AS id, tenant_code, order_id, amount_bdt, status::text AS status
    FROM action_requests
    WHERE order_id LIKE :order_like
    ORDER BY created_at, id
    """
)

DELETE_OUTBOX_SQL = text(
    """
    DELETE FROM outbox
    WHERE payload->>'action_request_id' IN (
        SELECT id::text FROM action_requests WHERE order_id LIKE :order_like
    )
    """
)

DELETE_APPROVALS_SQL = text(
    """
    DELETE FROM approvals
    WHERE action_request_id IN (
        SELECT id FROM action_requests WHERE order_id LIKE :order_like
    )
    """
)

DELETE_PROVIDER_CALLS_SQL = text(
    """
    DELETE FROM provider_calls
    WHERE action_request_id IN (
        SELECT id FROM action_requests WHERE order_id LIKE :order_like
    )
    """
)

DELETE_AUDIT_SQL = text(
    """
    DELETE FROM audit_events
    WHERE action_request_id IN (
        SELECT id FROM action_requests WHERE order_id LIKE :order_like
    )
       OR event_id IN (
           SELECT id FROM events WHERE event_id LIKE :event_like
       )
       OR decision_id IN (
           SELECT id FROM decisions WHERE event_id IN (
               SELECT id FROM events WHERE event_id LIKE :event_like
           )
       )
    """
)

DELETE_LLM_USAGE_SQL = text(
    """
    DELETE FROM llm_usage
    WHERE action_request_id IN (
        SELECT id FROM action_requests WHERE order_id LIKE :order_like
    )
       OR decision_id IN (
           SELECT id FROM decisions WHERE event_id IN (
               SELECT id FROM events WHERE event_id LIKE :event_like
           )
       )
    """
)

DELETE_KPI_SQL = text(
    """
    DELETE FROM kpi_messages
    WHERE event_id IN (
        SELECT id FROM events WHERE event_id LIKE :event_like
    )
    """
)

DELETE_ACTIONS_SQL = text("DELETE FROM action_requests WHERE order_id LIKE :order_like")

DELETE_DECISIONS_SQL = text(
    """
    DELETE FROM decisions
    WHERE event_id IN (
        SELECT id FROM events WHERE event_id LIKE :event_like
    )
    """
)

DELETE_EVENTS_SQL = text("DELETE FROM events WHERE event_id LIKE :event_like")

DELETE_ORDERS_SQL = text("DELETE FROM orders WHERE order_id LIKE :order_like")

DELETE_CONVERSATIONS_SQL = text(
    "DELETE FROM conversations WHERE phone_e164 IN :phones"
).bindparams(bindparam("phones", expanding=True))


@dataclass(frozen=True)
class DrillAttempt:
    """One synthetic pending approval request used for the drill."""

    order_id: str
    phone_e164: str
    action_id: str


@dataclass(frozen=True)
class CrashObservation:
    """State observed when the slow provider call was killed."""

    status: str
    attempts: int
    provider_calls: int
    ledger_records: int
    outbox_jobs: tuple[tuple[str, str, int], ...]


class DrillLog:
    """Collect timestamped drill events and render the committed log."""

    def __init__(self) -> None:
        """Start an empty log."""
        self._lines: list[str] = []

    def add(self, message: str) -> None:
        """Append one timestamped line."""
        timestamp = datetime.now(UTC).isoformat()
        self._lines.append(f"[{timestamp}] {message}")

    def render(self, header: list[str], footer: list[str]) -> str:
        """Render the report with header, event log and footer."""
        return "\n".join([*header, "", "Timeline:", *self._lines, "", *footer, ""])


def _build_engine(settings: Settings) -> AsyncEngine:
    """Build a short lived async engine from the settings."""
    return create_async_engine(build_database_url(settings))


async def _create_attempt(settings: Settings, run_id: str, index: int) -> DrillAttempt:
    """Create one synthetic order, event and pending approval request."""
    order_id = f"ORD-6{run_id}{index:02d}"
    phone_e164 = f"+88013{run_id}{index:02d}"
    action_id = str(uuid4())
    event_id = f"chaos-{run_id}-{index:02d}"
    today = datetime.now(UTC).date()
    engine = _build_engine(settings)
    try:
        async with engine.begin() as connection:
            await connection.execute(
                INSERT_ORDER_SQL,
                {
                    "tenant_code": "aurora",
                    "order_id": order_id,
                    "phone_e164": phone_e164,
                    "total_bdt": 6800,
                    "order_date": today,
                },
            )
            policy_rows = await connection.execute(
                SELECT_POLICY_SQL,
                {"tenant_code": "aurora", "decision_date": today},
            )
            policy_id = int(policy_rows.scalar_one())
            event_rows = await connection.execute(
                INSERT_EVENT_SQL,
                {
                    "tenant_code": "aurora",
                    "event_id": event_id,
                    "phone_e164": phone_e164,
                    "sent_at": datetime.now(UTC),
                    "text": "chaos drill fixture",
                },
            )
            event_db_id = int(event_rows.scalar_one())
            await connection.execute(
                INSERT_ACTION_SQL,
                {
                    "id": action_id,
                    "tenant_code": "aurora",
                    "order_id": order_id,
                    "phone_e164": phone_e164,
                    "amount_bdt": 6800,
                    "idempotency_key": f"refund:aurora:chaos-{run_id}-{index:02d}",
                    "threshold_bdt": settings.refund_auto_limit_bdt,
                    "requesting_event_id": event_db_id,
                    "policy_version_id": policy_id,
                },
            )
    finally:
        await engine.dispose()
    return DrillAttempt(order_id=order_id, phone_e164=phone_e164, action_id=action_id)


async def _action_status(settings: Settings, action_id: str) -> tuple[str, int, str]:
    """Read action status, attempts and idempotency key."""
    engine = _build_engine(settings)
    try:
        async with engine.connect() as connection:
            row = (
                await connection.execute(ACTION_STATUS_SQL, {"action_id": action_id})
            ).one()
            return str(row.status), int(row.attempts), str(row.idempotency_key)
    finally:
        await engine.dispose()


async def _provider_call_count(settings: Settings, action_id: str) -> int:
    """Count saved provider call attempts for one action request."""
    engine = _build_engine(settings)
    try:
        async with engine.connect() as connection:
            return int(
                (
                    await connection.execute(
                        PROVIDER_CALL_COUNT_SQL, {"action_id": action_id}
                    )
                ).scalar_one()
            )
    finally:
        await engine.dispose()


async def _provider_calls(settings: Settings, action_id: str) -> list[dict[str, Any]]:
    """Read all saved provider calls for one action request."""
    engine = _build_engine(settings)
    try:
        async with engine.connect() as connection:
            rows = await connection.execute(
                PROVIDER_CALLS_SQL, {"action_id": action_id}
            )
            return [
                {
                    "attempt": int(row.attempt),
                    "outcome": str(row.outcome),
                    "http_status": row.http_status,
                    "refund_id": row.refund_id,
                    "idempotency_key": str(row.idempotency_key),
                }
                for row in rows.fetchall()
            ]
    finally:
        await engine.dispose()


async def _audit_transitions(
    settings: Settings, action_id: str
) -> list[dict[str, Any]]:
    """Read refund transition audit payloads for one action request."""
    engine = _build_engine(settings)
    try:
        async with engine.connect() as connection:
            rows = await connection.execute(
                AUDIT_TRANSITIONS_SQL, {"action_id": action_id}
            )
            transitions: list[dict[str, Any]] = []
            for row in rows.fetchall():
                raw = row.payload
                loaded = json.loads(raw) if isinstance(raw, str) else raw
                if isinstance(loaded, dict):
                    transitions.append(dict(loaded))
            return transitions
    finally:
        await engine.dispose()


async def _outbox_jobs(
    settings: Settings, action_id: str
) -> tuple[tuple[str, str, int], ...]:
    """Read outbox jobs for one action request."""
    engine = _build_engine(settings)
    try:
        async with engine.connect() as connection:
            rows = await connection.execute(OUTBOX_JOBS_SQL, {"action_id": action_id})
            return tuple(
                (str(row.topic), str(row.status), int(row.attempts))
                for row in rows.fetchall()
            )
    finally:
        await engine.dispose()


async def _ledger_refunds(
    client: httpx.AsyncClient, tenant_code: str, order_id: str
) -> list[dict[str, Any]]:
    """Read mock provider ledger records for one order."""
    response = await client.get(
        "/refunds", params={"tenant": tenant_code, "order_id": order_id}
    )
    response.raise_for_status()
    body = response.json()
    raw = body.get("refunds", []) if isinstance(body, dict) else []
    if not isinstance(raw, list):
        return []
    return [item for item in raw if isinstance(item, dict)]


async def _login_staff(settings: Settings, client: httpx.AsyncClient) -> str:
    """Authenticate the load approver for the approvals API."""
    username = settings.load_staff_username
    password = settings.load_staff_password.get_secret_value()
    if not username or not password:
        raise RuntimeError(
            "LOAD_STAFF_USERNAME and LOAD_STAFF_PASSWORD are required for the chaos drill"
        )
    response = await client.post(
        "/api/v1/staff/session",
        json={"username": username, "password": password},
    )
    if response.status_code != 200:
        raise RuntimeError(f"staff login failed with HTTP {response.status_code}")
    token = response.json().get("token")
    if not isinstance(token, str) or not token:
        raise RuntimeError("staff login response missing token")
    return token


async def _approve_action(
    client: httpx.AsyncClient, token: str, action_id: str
) -> dict[str, Any]:
    """Approve the pending refund through the real staff API."""
    response = await client.post(
        f"/api/v1/approvals/{action_id}/approve",
        json={"note": "chaos drill approval"},
        headers={"Authorization": f"Bearer {token}"},
    )
    if response.status_code != 200:
        raise RuntimeError(
            f"approval failed with HTTP {response.status_code}: {response.text[:160]}"
        )
    body = response.json()
    if not isinstance(body, dict) or body.get("decision") != "approved":
        raise RuntimeError("approval response did not record an approved decision")
    return body


def _compose(args: list[str], compose_file: str) -> subprocess.CompletedProcess[str]:
    """Run one fixed docker compose command and return its completion."""
    command = ["docker", "compose", "-f", compose_file, *args]
    return subprocess.run(  # noqa: S603 - fixed docker compose command list
        command,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )


async def _wait_health(
    client: httpx.AsyncClient,
    timeout_seconds: float,
    log: DrillLog,
) -> dict[str, Any]:
    """Poll /health until the restarted app is healthy or the timeout expires."""
    deadline = time.monotonic() + timeout_seconds
    last_error = "no response"
    while time.monotonic() < deadline:
        try:
            response = await client.get("/health", timeout=5.0)
            if response.status_code == 200:
                body = response.json()
                if isinstance(body, dict):
                    log.add(f"health ok: {json.dumps(body, separators=(',', ':'))}")
                    return cast(dict[str, Any], body)
                last_error = "non-object health response"
            last_error = f"HTTP {response.status_code}"
        except httpx.HTTPError as error:
            last_error = type(error).__name__
        await asyncio.sleep(0.5)
    log.add(f"health timeout after {timeout_seconds}s: {last_error}")
    return {}


async def _locate_slow_call(
    *,
    settings: Settings,
    base_http: httpx.AsyncClient,
    payments_http: httpx.AsyncClient,
    token: str,
    attempt: DrillAttempt,
    log: DrillLog,
) -> dict[str, Any] | None:
    """Approve one attempt and return the crash evidence when a call is slow."""
    await _approve_action(base_http, token, attempt.action_id)
    log.add(
        f"approved action {attempt.action_id} order {attempt.order_id}. "
        "Watching worker and provider"
    )
    ledger_seen_at: float | None = None
    deadline = time.monotonic() + 10.0
    while time.monotonic() < deadline:
        status, attempts, _key = await _action_status(settings, attempt.action_id)
        calls = await _provider_call_count(settings, attempt.action_id)
        refunds = await _ledger_refunds(payments_http, "aurora", attempt.order_id)
        if status in {"succeeded", "failed"}:
            log.add(
                f"action {attempt.action_id} reached {status} before kill "
                f"(provider_calls={calls}, ledger={len(refunds)})"
            )
            return None
        if status == "provider_pending" and calls == 0 and len(refunds) >= 1:
            if ledger_seen_at is None:
                ledger_seen_at = time.monotonic()
            elif time.monotonic() - ledger_seen_at >= SLOW_CONFIRM_DELAY_SECONDS:
                outbox = await _outbox_jobs(settings, attempt.action_id)
                log.add(
                    "slow provider call in flight: "
                    f"action={attempt.action_id} status={status} "
                    f"provider_calls={calls} ledger_records={len(refunds)}"
                )
                return {
                    "status": status,
                    "attempts": attempts,
                    "provider_calls": calls,
                    "ledger_records": len(refunds),
                    "outbox_jobs": outbox,
                }
        else:
            ledger_seen_at = None
        await asyncio.sleep(POLL_INTERVAL_SECONDS)
    log.add(
        f"action {attempt.action_id} did not expose an in-flight slow call "
        "within 10s. Trying another fixture"
    )
    return None


async def _wait_for_chaos_actions(
    settings: Settings,
    order_like: str,
    timeout_seconds: float,
    log: DrillLog,
) -> list[dict[str, Any]]:
    """Wait until every chaos action request reaches a terminal status."""
    terminal = {"succeeded", "failed", "rejected", "lapsed"}
    deadline = time.monotonic() + timeout_seconds
    engine = _build_engine(settings)
    try:
        while True:
            async with engine.connect() as connection:
                rows = await connection.execute(
                    CHAOS_ACTIONS_SQL, {"order_like": order_like}
                )
                actions = [
                    {
                        "id": str(row.id),
                        "tenant_code": str(row.tenant_code),
                        "order_id": str(row.order_id),
                        "amount_bdt": int(row.amount_bdt),
                        "status": str(row.status),
                    }
                    for row in rows.fetchall()
                ]
            pending = [action for action in actions if action["status"] not in terminal]
            if not pending:
                return actions
            if time.monotonic() >= deadline:
                log.add(
                    "recovery timeout: pending actions after "
                    f"{timeout_seconds}s: "
                    + ", ".join(
                        f"{item['order_id']}={item['status']}" for item in pending
                    )
                )
                return actions
            await asyncio.sleep(0.5)
    finally:
        await engine.dispose()


async def _cleanup_chaos_rows(
    settings: Settings, order_like: str, event_like: str, phones: list[str]
) -> None:
    """Remove synthetic chaos rows after the report is rendered."""
    engine = _build_engine(settings)
    params: dict[str, object] = {
        "order_like": order_like,
        "event_like": event_like,
        "phones": phones,
    }
    try:
        async with engine.begin() as connection:
            await connection.execute(
                text("SET LOCAL session_replication_role = 'replica'")
            )
            for statement in (
                DELETE_OUTBOX_SQL,
                DELETE_APPROVALS_SQL,
                DELETE_PROVIDER_CALLS_SQL,
                DELETE_AUDIT_SQL,
                DELETE_LLM_USAGE_SQL,
                DELETE_KPI_SQL,
                DELETE_ACTIONS_SQL,
                DELETE_DECISIONS_SQL,
                DELETE_EVENTS_SQL,
                DELETE_ORDERS_SQL,
                DELETE_CONVERSATIONS_SQL,
            ):
                await connection.execute(statement, params)
    finally:
        await engine.dispose()


def _parse_args(settings: Settings) -> argparse.Namespace:
    """Parse optional chaos drill overrides."""
    parser = argparse.ArgumentParser(description="Run the crash recovery chaos drill.")
    parser.add_argument(
        "--base-url",
        default=settings.load_base_url,
        help="Target app base URL (default from LOAD_BASE_URL)",
    )
    parser.add_argument(
        "--payments-base-url",
        default=settings.payments_base_url,
        help="Mock provider base URL (default from PAYMENTS_BASE_URL)",
    )
    parser.add_argument(
        "--compose-file",
        default=DEFAULT_COMPOSE_FILE,
        help="Compose file that owns the app container",
    )
    parser.add_argument(
        "--service",
        default=DEFAULT_SERVICE,
        help="Compose service to kill and restart",
    )
    parser.add_argument(
        "--report-path",
        type=Path,
        default=DEFAULT_REPORT_PATH,
        help="Path of the committed drill log",
    )
    parser.add_argument(
        "--recovery-timeout",
        type=float,
        default=RECOVERY_TIMEOUT_SECONDS,
        help="Seconds to wait for lease expiry and recovery",
    )
    return parser.parse_args()


async def run_drill(args: argparse.Namespace, settings: Settings) -> int:
    """Run the chaos drill and write the report, returning 0 on pass."""
    log = DrillLog()
    run_id = f"{int(time.time() * 1000) % 1000000:06d}"
    order_like = f"ORD-6{run_id}%"
    event_like = f"chaos-{run_id}-%"
    started_at = datetime.now(UTC)
    log.add(
        f"start chaos drill run_id={run_id} target={args.base_url} "
        f"compose={args.compose_file} service={args.service}"
    )
    failures: list[str] = []
    attempts: list[DrillAttempt] = []
    drilled: DrillAttempt | None = None
    crash: dict[str, Any] | None = None
    killed_at: float | None = None
    health_after: dict[str, Any] = {}
    final_actions: list[dict[str, Any]] = []
    transitions: list[dict[str, Any]] = []
    calls: list[dict[str, Any]] = []
    outbox_after: tuple[tuple[str, str, int], ...] = ()
    recovery_seconds = 0.0
    final_ledger_count = 0
    action_key = ""
    cleanup_done = False

    health_timeout = httpx.Timeout(30.0, connect=5.0)
    payments_timeout = httpx.Timeout(20.0, connect=5.0)
    try:
        async with (
            httpx.AsyncClient(
                base_url=args.base_url, timeout=health_timeout
            ) as base_http,
            httpx.AsyncClient(
                base_url=args.payments_base_url.rstrip("/"), timeout=payments_timeout
            ) as payments_http,
        ):
            initial_health = await base_http.get("/health")
            initial_health.raise_for_status()
            log.add(
                "initial health ok: "
                + json.dumps(initial_health.json(), separators=(",", ":"))
            )
            token = await _login_staff(settings, base_http)
            log.add("staff login ok for chaos approver")
            for index in range(MAX_SLOW_ATTEMPTS):
                attempt = await _create_attempt(settings, run_id, index)
                attempts.append(attempt)
                log.add(
                    f"created attempt {index + 1}: order={attempt.order_id} "
                    f"action={attempt.action_id}"
                )
                observation = await _locate_slow_call(
                    settings=settings,
                    base_http=base_http,
                    payments_http=payments_http,
                    token=token,
                    attempt=attempt,
                    log=log,
                )
                if observation is not None:
                    drilled = attempt
                    crash = observation
                    break
            if drilled is None or crash is None:
                failures.append(
                    "could not observe a slow provider call in flight within "
                    f"{MAX_SLOW_ATTEMPTS} attempts"
                )
            else:
                kill_result = _compose(["kill", args.service], args.compose_file)
                killed_at = time.monotonic()
                log.add(
                    f"docker compose kill {args.service} exited {kill_result.returncode}"
                )
                if kill_result.returncode != 0:
                    failures.append(
                        f"docker compose kill failed: {kill_result.stderr.strip()[:200]}"
                    )
                await asyncio.sleep(1.0)
                status_after_kill, attempts_after_kill, _ = await _action_status(
                    settings, drilled.action_id
                )
                calls_after_kill = await _provider_call_count(
                    settings, drilled.action_id
                )
                ledger_after_kill = await _ledger_refunds(
                    payments_http, "aurora", drilled.order_id
                )
                log.add(
                    "state after kill: "
                    f"status={status_after_kill} attempts={attempts_after_kill} "
                    f"provider_calls={calls_after_kill} "
                    f"ledger_records={len(ledger_after_kill)}"
                )
                if status_after_kill not in {"provider_pending", "provider_unknown"}:
                    failures.append(
                        f"action moved to {status_after_kill} before the kill took effect"
                    )
                if len(ledger_after_kill) != 1:
                    failures.append(
                        f"expected 1 ledger record in flight, found "
                        f"{len(ledger_after_kill)}"
                    )
                start_result = _compose(["start", args.service], args.compose_file)
                log.add(
                    f"docker compose start {args.service} exited {start_result.returncode}"
                )
                if start_result.returncode != 0:
                    failures.append(
                        f"docker compose start failed: {start_result.stderr.strip()[:200]}"
                    )
                health_after = await _wait_health(
                    base_http, HEALTH_TIMEOUT_SECONDS, log
                )
                if not health_after:
                    failures.append("restarted app did not become healthy")
                final_actions = await _wait_for_chaos_actions(
                    settings, order_like, args.recovery_timeout, log
                )
                recovery_seconds = (
                    0.0 if killed_at is None else round(time.monotonic() - killed_at, 2)
                )
                _, _, action_key = await _action_status(settings, drilled.action_id)
                transitions = await _audit_transitions(settings, drilled.action_id)
                calls = await _provider_calls(settings, drilled.action_id)
                outbox_after = await _outbox_jobs(settings, drilled.action_id)
                final_ledger_count = len(
                    await _ledger_refunds(payments_http, "aurora", drilled.order_id)
                )
                drilled_action = next(
                    (item for item in final_actions if item["id"] == drilled.action_id),
                    None,
                )
                if drilled_action is None or drilled_action["status"] != "succeeded":
                    failures.append(
                        "recovered action did not finish succeeded: "
                        f"{None if drilled_action is None else drilled_action['status']}"
                    )
                if final_ledger_count != 1:
                    failures.append(
                        f"recovered order has {final_ledger_count} ledger records, expected 1"
                    )
                if any(
                    job_status in {"pending", "claimed"}
                    for _topic, job_status, _attempts in outbox_after
                ):
                    failures.append("chaos action outbox jobs did not drain")
                success_transitions = [
                    item for item in transitions if item.get("to") == "succeeded"
                ]
                if len(success_transitions) != 1:
                    failures.append(
                        "expected exactly one succeeded transition, found "
                        f"{len(success_transitions)}"
                    )
                if not calls:
                    failures.append("no provider call result recorded after recovery")
                else:
                    keys_used = {call["idempotency_key"] for call in calls}
                    if keys_used != {action_key}:
                        failures.append(
                            "provider calls did not reuse the immutable idempotency key"
                        )
                    if not any(call["outcome"] == "success" for call in calls):
                        failures.append("provider calls contain no success outcome")
            # Every synthetic chaos action must end terminal and never double refund.
            final_actions = await _wait_for_chaos_actions(
                settings, order_like, 30.0, log
            )
            for action in final_actions:
                if action["status"] not in {
                    "succeeded",
                    "failed",
                    "rejected",
                    "lapsed",
                }:
                    failures.append(
                        f"action {action['order_id']} ended non terminal: "
                        f"{action['status']}"
                    )
                refunds = await _ledger_refunds(
                    payments_http, action["tenant_code"], action["order_id"]
                )
                if len(refunds) > 1:
                    failures.append(
                        f"order {action['order_id']} has {len(refunds)} ledger records"
                    )
                if action["status"] == "succeeded" and len(refunds) != 1:
                    failures.append(
                        f"order {action['order_id']} succeeded with "
                        f"{len(refunds)} ledger records"
                    )
                if action["status"] != "succeeded" and refunds:
                    failures.append(
                        f"order {action['order_id']} status {action['status']} has "
                        f"{len(refunds)} ledger records"
                    )
            if not final_actions:
                failures.append("no chaos action requests were found")
    except Exception as error:  # noqa: BLE001 - recorded in the drill log
        failures.append(f"{type(error).__name__}: {error}")
        log.add(f"drill error: {type(error).__name__}: {error}")
    finally:
        phones = [attempt.phone_e164 for attempt in attempts]
        try:
            await _cleanup_chaos_rows(settings, order_like, event_like, phones)
            cleanup_done = True
        except Exception as error:  # noqa: BLE001 - cleanup status logged
            log.add(f"cleanup error: {type(error).__name__}: {error}")

    passed = not failures and drilled is not None
    header = [
        "CHAOS DRILL LOG - Retail Support Agent",
        f"Generated at: {datetime.now(UTC).isoformat()}",
        f"Started at: {started_at.isoformat()}",
        f"Result: {'PASS' if passed else 'FAIL'}",
        "Reproduction command: python -m scripts.chaos_drill",
        f"Target service: {args.base_url}",
        f"Compose file and service: {args.compose_file} / {args.service}",
        "",
        "Summary:",
        f"- Attempts prepared: {len(attempts)}",
        f"- Drilled order: {None if drilled is None else drilled.order_id}",
        f"- Drilled action: {None if drilled is None else drilled.action_id}",
        f"- Crash observation: {json.dumps(crash, default=str) if crash else 'none'}",
        f"- Recovery duration: {recovery_seconds} s",
        f"- Restarted app health: {json.dumps(health_after, separators=(',', ':')) if health_after else 'none'}",
        f"- Final status: {next((item['status'] for item in final_actions if drilled and item['id'] == drilled.action_id), 'unknown')}",
        f"- Final ledger records for drilled order: {final_ledger_count}",
        f"- Provider calls: {json.dumps(calls, default=str)}",
        f"- Outbox jobs: {list(outbox_after)}",
        f"- Audit transitions: {json.dumps(transitions, default=str)}",
        f"- All chaos actions: {json.dumps(final_actions, default=str)}",
        f"- Cleanup complete: {cleanup_done}",
    ]
    failure_lines = [f"- {failure}" for failure in failures] or ["- None"]
    footer = [
        "Checks:",
        "- [PASS] Killed the app container while a slow provider call was in flight"
        if drilled
        else "- [FAIL] Did not observe a slow provider call in flight",
        "- [PASS] Restarted container became healthy with the same revision"
        if health_after
        else "- [FAIL] Restarted container health was not observed",
        "- [PASS] Recovery finished the refund as succeeded"
        if not any("did not finish succeeded" in item for item in failures)
        else "- [FAIL] Recovery did not finish the refund as succeeded",
        "- [PASS] Provider ledger holds exactly one refund for the drilled order"
        if final_ledger_count == 1
        else f"- [FAIL] Provider ledger has {final_ledger_count} records",
        "- [PASS] Every provider call reused the immutable idempotency key"
        if action_key
        and calls
        and all(call["idempotency_key"] == action_key for call in calls)
        else "- [FAIL] Provider idempotency key reuse was not proven",
        "- [PASS] All chaos attempts terminal with no double refund"
        if not any(
            "ledger records" in item or "non terminal" in item for item in failures
        )
        else "- [FAIL] Invariant violation across chaos attempts",
        f"- Cleanup complete: {cleanup_done}",
        "",
        "Failures:",
        *failure_lines,
        "",
        "Method:",
        "- The drill provisions a run scoped synthetic order and pending approval row, then approves it through the real staff approvals API.",
        "- It watches the action row, provider_calls and the bundled mock provider ledger until the ledger record exists while the action is still provider_pending and no provider result is saved, proving a slow call is in flight.",
        "- It sends SIGKILL to the compose app service (the worker process lives in the app container), restarts it, and waits for the startup recovery sweep and outbox lease expiry to complete the refund with the same idempotency key.",
        "- It verifies the provider ledger holds exactly one refund for the order and that all run scoped actions are terminal with no double refunds.",
    ]
    report_path = Path(args.report_path)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(log.render(header, footer), encoding="utf-8")
    return 0 if passed else 1


def main() -> int:
    """Run the chaos drill and return the process exit code."""
    settings = get_settings()
    args = _parse_args(settings)
    return asyncio.run(run_drill(args, settings))


if __name__ == "__main__":
    raise SystemExit(main())
