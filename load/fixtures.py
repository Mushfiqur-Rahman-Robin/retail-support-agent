"""Run scoped load fixtures: synthetic orders and the approval race request.

The load test drives the deployed service over HTTP with 50 concurrent
customers. Every conversation needs a private phone and a matching order so
out-of-order and duplicate deliveries stay isolated, and the rate limiter
burstable token bucket stays below its burst of five. Fixtures are written
directly to the datastore before Locust starts and removed after the report
is generated, matching the evaluation fixture approach (ED-44).

One pending approval request is created for the two approver race task. It
uses the real approvals API through staff authentication, so the race tests
the same optimistic concurrency guard as production (FR-11, EC-Y-14).
"""

import json
import time
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, ConfigDict
from sqlalchemy import bindparam, text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from src.config import Settings
from src.infrastructure.database import build_database_url

DEFAULT_FIXTURE_POOL_SIZE: int = 4000
"""Enough one-session fixtures for fifty users over five minutes (SPEC 17)."""

RACE_FIXTURE_INDEX: int = 9999
"""Order index reserved for the approval race request."""

TENANTS: tuple[str, ...] = ("aurora", "bytekart", "greenleaf")
"""Brands rotated across the synthetic customer conversations."""

REFUND_TENANT: str = "aurora"
"""Brand used for the deterministic auto refund conversations."""

REFUND_EVERY: int = 9
"""Approximately one in nine conversations exercises the auto refund path."""

INSERT_ORDER_SQL = text(
    """
    INSERT INTO orders (tenant_code, order_id, phone_e164, item, qty, total_bdt,
                        order_date, status, payment_method, address, quality_flags)
    VALUES (:tenant_code, :order_id, :phone_e164, :item, 1, :total_bdt,
            :order_date, :status, :payment_method, NULL, CAST('{}' AS jsonb))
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

DELETE_OUTBOX_SQL = text(
    """
    DELETE FROM outbox
    WHERE payload->>'action_request_id' IN (
        SELECT id::text FROM action_requests
        WHERE order_id LIKE :order_like
           OR requesting_event_id IN (
               SELECT id FROM events
               WHERE event_id LIKE :load_like OR event_id LIKE :race_like
           )
    )
    """
)

DELETE_APPROVALS_SQL = text(
    """
    DELETE FROM approvals
    WHERE action_request_id IN (
        SELECT id FROM action_requests
        WHERE order_id LIKE :order_like
           OR requesting_event_id IN (
               SELECT id FROM events
               WHERE event_id LIKE :load_like OR event_id LIKE :race_like
           )
    )
    """
)

DELETE_PROVIDER_CALLS_SQL = text(
    """
    DELETE FROM provider_calls
    WHERE action_request_id IN (
        SELECT id FROM action_requests
        WHERE order_id LIKE :order_like
           OR requesting_event_id IN (
               SELECT id FROM events
               WHERE event_id LIKE :load_like OR event_id LIKE :race_like
           )
    )
    """
)

DELETE_AUDIT_SQL = text(
    """
    DELETE FROM audit_events
    WHERE event_id IN (
        SELECT id FROM events WHERE event_id LIKE :load_like OR event_id LIKE :race_like
    )
       OR action_request_id IN (
           SELECT id FROM action_requests
           WHERE order_id LIKE :order_like
              OR requesting_event_id IN (
                  SELECT id FROM events
                  WHERE event_id LIKE :load_like OR event_id LIKE :race_like
              )
       )
       OR decision_id IN (
           SELECT id FROM decisions
           WHERE event_id IN (
               SELECT id FROM events
               WHERE event_id LIKE :load_like OR event_id LIKE :race_like
           )
       )
       OR payload->>'action_request_id' IN (
           SELECT id::text FROM action_requests
           WHERE order_id LIKE :order_like
              OR requesting_event_id IN (
                  SELECT id FROM events
                  WHERE event_id LIKE :load_like OR event_id LIKE :race_like
              )
       )
    """
)

DELETE_LLM_USAGE_SQL = text(
    """
    DELETE FROM llm_usage
    WHERE decision_id IN (
        SELECT id FROM decisions
        WHERE event_id IN (
            SELECT id FROM events
            WHERE event_id LIKE :load_like OR event_id LIKE :race_like
        )
    )
       OR action_request_id IN (
           SELECT id FROM action_requests
           WHERE order_id LIKE :order_like
              OR requesting_event_id IN (
                  SELECT id FROM events
                  WHERE event_id LIKE :load_like OR event_id LIKE :race_like
              )
       )
    """
)

DELETE_KPI_SQL = text(
    """
    DELETE FROM kpi_messages
    WHERE event_id IN (
        SELECT id FROM events
        WHERE event_id LIKE :load_like OR event_id LIKE :race_like
    )
    """
)

DELETE_HANDOVERS_SQL = text(
    """
    DELETE FROM handovers
    WHERE requesting_event_id IN (
        SELECT id FROM events
        WHERE event_id LIKE :load_like OR event_id LIKE :race_like
    )
    """
)

DELETE_ACTIONS_SQL = text(
    """
    DELETE FROM action_requests
    WHERE order_id LIKE :order_like
       OR requesting_event_id IN (
           SELECT id FROM events
           WHERE event_id LIKE :load_like OR event_id LIKE :race_like
       )
    """
)

DELETE_DECISIONS_SQL = text(
    """
    DELETE FROM decisions
    WHERE event_id IN (
        SELECT id FROM events
        WHERE event_id LIKE :load_like OR event_id LIKE :race_like
    )
    """
)

DELETE_EVENTS_SQL = text(
    "DELETE FROM events WHERE event_id LIKE :load_like OR event_id LIKE :race_like"
)

DELETE_ORDERS_SQL = text("DELETE FROM orders WHERE order_id LIKE :order_like")

DELETE_CONVERSATIONS_SQL = text(
    "DELETE FROM conversations WHERE phone_e164 IN :phones"
).bindparams(bindparam("phones", expanding=True))


class LoadFixture(BaseModel):
    """One synthetic customer conversation fixture for the load run."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    tenant_code: str
    phone_e164: str
    order_id: str
    kind: str


class LoadRun(BaseModel):
    """All fixtures and identifiers owned by one load run."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    run_id: str
    event_prefix: str
    race_event_prefix: str
    order_prefix: str
    fixtures: tuple[LoadFixture, ...]
    race_order_id: str
    race_phone_e164: str
    race_action_id: str


def _build_engine(settings: Settings) -> AsyncEngine:
    """Build a short lived async engine for fixture setup and cleanup."""
    return create_async_engine(build_database_url(settings))


def _new_run_id() -> str:
    """Return a four digit run identifier embedded in order ids and phones."""
    return f"{int(time.time() * 1000) % 10000:04d}"


def _fixture_spec(index: int, run_id: str, today: date) -> dict[str, Any]:
    """Build one order row and its matching Locust fixture metadata."""
    order_id = f"ORD-7{run_id}{index:04d}"
    phone_e164 = f"+88013{run_id}{index:04d}"
    if index % REFUND_EVERY == 0:
        tenant = REFUND_TENANT
        kind = "refund"
        item = "Jamdani saree"
        total = 1500
        status = "delivered"
        payment = "bkash"
    else:
        tenant = TENANTS[index % len(TENANTS)]
        kind = "status"
        if tenant == "aurora":
            item, total, status, payment = "Jamdani saree", 1500, "delivered", "bkash"
        elif tenant == "bytekart":
            item, total, status, payment = "Power bank", 1500, "placed", "card"
        else:
            item, total, status, payment = "Honey 500g", 1300, "placed", "cod"
    return {
        "tenant_code": tenant,
        "order_id": order_id,
        "phone_e164": phone_e164,
        "item": item,
        "total_bdt": total,
        "order_date": today,
        "status": status,
        "payment_method": payment,
        "kind": kind,
    }


async def create_load_fixtures(
    settings: Settings, pool_size: int = DEFAULT_FIXTURE_POOL_SIZE
) -> LoadRun:
    """Provision the order pool and the pending approval race request."""
    run_id = _new_run_id()
    event_prefix = f"load-{run_id}-"
    race_event_prefix = f"loadrace-{run_id}-"
    order_prefix = f"ORD-7{run_id}"
    today = datetime.now(UTC).date()

    fixture_specs = [_fixture_spec(index, run_id, today) for index in range(pool_size)]
    race_order_id = f"{order_prefix}{RACE_FIXTURE_INDEX:04d}"
    race_phone_e164 = f"+88013{run_id}{RACE_FIXTURE_INDEX:04d}"
    race_action_id = str(uuid4())
    race_row = {
        "tenant_code": REFUND_TENANT,
        "order_id": race_order_id,
        "phone_e164": race_phone_e164,
        "item": "Jamdani saree",
        "total_bdt": 6800,
        "order_date": today,
        "status": "delivered",
        "payment_method": "bkash",
    }
    order_specs = [
        {
            "tenant_code": spec["tenant_code"],
            "order_id": spec["order_id"],
            "phone_e164": spec["phone_e164"],
            "item": spec["item"],
            "total_bdt": spec["total_bdt"],
            "order_date": spec["order_date"],
            "status": spec["status"],
            "payment_method": spec["payment_method"],
        }
        for spec in fixture_specs
    ]
    order_specs.append(race_row)

    engine = _build_engine(settings)
    try:
        async with engine.begin() as connection:
            await connection.execute(INSERT_ORDER_SQL, order_specs)
            policy_rows = await connection.execute(
                SELECT_POLICY_SQL,
                {
                    "tenant_code": REFUND_TENANT,
                    "decision_date": today,
                },
            )
            policy_id = int(policy_rows.scalar_one())
            event_rows = await connection.execute(
                INSERT_EVENT_SQL,
                {
                    "tenant_code": REFUND_TENANT,
                    "event_id": f"{race_event_prefix}pending",
                    "phone_e164": race_phone_e164,
                    "sent_at": datetime.now(UTC),
                    "text": "load race fixture",
                },
            )
            event_db_id = int(event_rows.scalar_one())
            await connection.execute(
                INSERT_ACTION_SQL,
                {
                    "id": race_action_id,
                    "tenant_code": REFUND_TENANT,
                    "order_id": race_order_id,
                    "phone_e164": race_phone_e164,
                    "amount_bdt": 6800,
                    "idempotency_key": f"refund:{REFUND_TENANT}:loadrace-{run_id}",
                    "threshold_bdt": settings.refund_auto_limit_bdt,
                    "requesting_event_id": event_db_id,
                    "policy_version_id": policy_id,
                },
            )
    finally:
        await engine.dispose()

    fixtures = tuple(
        LoadFixture(
            tenant_code=str(spec["tenant_code"]),
            phone_e164=str(spec["phone_e164"]),
            order_id=str(spec["order_id"]),
            kind=str(spec["kind"]),
        )
        for spec in fixture_specs
    )
    return LoadRun(
        run_id=run_id,
        event_prefix=event_prefix,
        race_event_prefix=race_event_prefix,
        order_prefix=order_prefix,
        fixtures=fixtures,
        race_order_id=race_order_id,
        race_phone_e164=race_phone_e164,
        race_action_id=race_action_id,
    )


def write_fixtures_file(load_run: LoadRun, path: Path) -> None:
    """Write the Locust fixture pool as JSON readable by the load users."""
    payload = {
        "run_id": load_run.run_id,
        "event_prefix": load_run.event_prefix,
        "fixtures": [fixture.model_dump(mode="json") for fixture in load_run.fixtures],
    }
    path.write_text(json.dumps(payload), encoding="utf-8")


async def cleanup_load_fixtures(settings: Settings, load_run: LoadRun) -> None:
    """Remove every event, decision, action and fixture order of the load run."""
    engine = _build_engine(settings)
    params: dict[str, object] = {
        "load_like": f"{load_run.event_prefix}%",
        "race_like": f"{load_run.race_event_prefix}%",
        "order_like": f"{load_run.order_prefix}%",
        "phones": [fixture.phone_e164 for fixture in load_run.fixtures]
        + [load_run.race_phone_e164],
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
                DELETE_HANDOVERS_SQL,
                DELETE_ACTIONS_SQL,
                DELETE_DECISIONS_SQL,
                DELETE_EVENTS_SQL,
                DELETE_ORDERS_SQL,
                DELETE_CONVERSATIONS_SQL,
            ):
                await connection.execute(statement, params)
    finally:
        await engine.dispose()
