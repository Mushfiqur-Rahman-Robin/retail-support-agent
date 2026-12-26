"""Evaluation fixtures created directly in the datastore before the HTTP suite.

The seed export is frozen byte identical (ED-06) and contains no orders with
totals exactly 2000 or 2001, no controllable order dates for the GreenLeaf
24 hour damage cases, and no fresh phones for isolated scenario state. The
evaluation runner therefore provisions run scoped fixture orders before
driving the service strictly over HTTP, and removes them after the run.
"""

import json
import time
from collections.abc import AsyncIterator, Sequence
from datetime import UTC, date, datetime, timedelta
from typing import Any, Protocol, cast

import redis.asyncio as redis
from pydantic import BaseModel, ConfigDict
from sqlalchemy import bindparam, text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from src.config import Settings
from src.infrastructure.database import build_database_url
from src.observability import get_logger

logger = get_logger(__name__)

SEED_EVAL_PHONES: tuple[str, ...] = (
    "+8801711000001",
    "+8801711000002",
    "+8801711000003",
    "+8801799999999",
    "+8801799999998",
    "+8801799999997",
    "+8801799999996",
    "+8801799999995",
    "+8801799999994",
)
"""Seed and synthetic phones whose conversation state the eval run resets."""


class RedisScanClient(Protocol):
    """The typed subset of the Redis client used for setup reset."""

    def scan_iter(self, match: str) -> AsyncIterator[bytes | str]:
        """Iterate keys matching a pattern."""
        ...

    async def delete(
        self,
        *names: bytes | str,
    ) -> int:
        """Delete keys."""
        _ = names
        raise NotImplementedError

    async def aclose(self) -> None:
        """Close the client connection."""
        ...


INSERT_ORDER_SQL = text(
    """
    INSERT INTO orders (tenant_code, order_id, phone_e164, item, qty, total_bdt,
                        order_date, status, payment_method, address, quality_flags)
    VALUES (:tenant_code, :order_id, :phone_e164, :item, :qty, :total_bdt,
            :order_date, :status, :payment_method, :address,
            CAST(:quality_flags AS jsonb))
    """
)

DELETE_OUTBOX_SQL = text(
    """
    DELETE FROM outbox
    WHERE payload->>'action_request_id' IN (
        SELECT id::text FROM action_requests
        WHERE requesting_event_id IN (
            SELECT id FROM events WHERE event_id LIKE :prefix
        )
        OR order_id IN :order_ids
    )
    """
).bindparams(bindparam("order_ids", expanding=True))

DELETE_APPROVALS_SQL = text(
    """
    DELETE FROM approvals
    WHERE action_request_id IN (
        SELECT id FROM action_requests
        WHERE requesting_event_id IN (
            SELECT id FROM events WHERE event_id LIKE :prefix
        )
        OR order_id IN :order_ids
    )
    """
).bindparams(bindparam("order_ids", expanding=True))

DELETE_PROVIDER_CALLS_SQL = text(
    """
    DELETE FROM provider_calls
    WHERE action_request_id IN (
        SELECT id FROM action_requests
        WHERE requesting_event_id IN (
            SELECT id FROM events WHERE event_id LIKE :prefix
        )
        OR order_id IN :order_ids
    )
    """
).bindparams(bindparam("order_ids", expanding=True))

DELETE_AUDIT_SQL = text(
    """
    DELETE FROM audit_events
    WHERE event_id IN (SELECT id FROM events WHERE event_id LIKE :prefix)
       OR action_request_id IN (
           SELECT id FROM action_requests
           WHERE requesting_event_id IN (
               SELECT id FROM events WHERE event_id LIKE :prefix
           )
           OR order_id IN :order_ids
       )
       OR decision_id IN (
           SELECT id FROM decisions
           WHERE event_id IN (SELECT id FROM events WHERE event_id LIKE :prefix)
       )
       OR payload->>'action_request_id' IN (
           SELECT id::text FROM action_requests
           WHERE requesting_event_id IN (
               SELECT id FROM events WHERE event_id LIKE :prefix
           )
           OR order_id IN :order_ids
       )
    """
).bindparams(bindparam("order_ids", expanding=True))

DELETE_LLM_USAGE_SQL = text(
    """
    DELETE FROM llm_usage
    WHERE decision_id IN (
        SELECT id FROM decisions
        WHERE event_id IN (SELECT id FROM events WHERE event_id LIKE :prefix)
    )
    OR action_request_id IN (
        SELECT id FROM action_requests
        WHERE requesting_event_id IN (
            SELECT id FROM events WHERE event_id LIKE :prefix
        )
        OR order_id IN :order_ids
    )
    """
).bindparams(bindparam("order_ids", expanding=True))

DELETE_KPI_SQL = text(
    """
    DELETE FROM kpi_messages
    WHERE event_id IN (SELECT id FROM events WHERE event_id LIKE :prefix)
    """
)
DELETE_MEDIA_UPLOADS_SQL = text(
    """
    DELETE FROM media_uploads
    WHERE id::text IN :media_refs
    """
).bindparams(bindparam("media_refs", expanding=True))


DELETE_ACTIONS_SQL = text(
    """
    DELETE FROM action_requests
    WHERE requesting_event_id IN (
        SELECT id FROM events WHERE event_id LIKE :prefix
    )
    OR order_id IN :order_ids
    """
).bindparams(bindparam("order_ids", expanding=True))

DELETE_HANDOVERS_SQL = text(
    """
    DELETE FROM handovers
    WHERE requesting_event_id IN (
        SELECT id FROM events WHERE event_id LIKE :prefix
    )
    """
)

DELETE_DECISIONS_SQL = text(
    """
    DELETE FROM decisions
    WHERE event_id IN (SELECT id FROM events WHERE event_id LIKE :prefix)
    """
)

DELETE_EVENTS_SQL = text("DELETE FROM events WHERE event_id LIKE :prefix")

DELETE_ORDERS_SQL = text("DELETE FROM orders WHERE order_id IN :order_ids").bindparams(
    bindparam("order_ids", expanding=True)
)

DELETE_CONVERSATIONS_SQL = text(
    "DELETE FROM conversations WHERE phone_e164 IN :phones"
).bindparams(bindparam("phones", expanding=True))


class EvalOrderFixture(BaseModel):
    """One fixture order provisioned for a run."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    key: str
    tenant_code: str
    order_id: str
    phone_e164: str
    item: str
    total_bdt: int
    order_date: date
    status: str
    payment_method: str


class EvalFixtures(BaseModel):
    """All fixtures for one evaluation run and their cleanup handle."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    run_id: str
    event_prefix: str
    orders: dict[str, EvalOrderFixture]
    all_phone_e164: tuple[str, ...]


def _build_engine(settings: Settings) -> AsyncEngine:
    """Build a short lived async engine for fixture setup and cleanup."""
    return create_async_engine(build_database_url(settings))


async def reset_eval_runtime_state(settings: Settings) -> None:
    """Clear shared Redis hot state so repeated evaluation runs are deterministic."""
    if not settings.redis_url:
        return
    client = cast(RedisScanClient, redis.from_url(settings.redis_url))
    try:
        keys: list[bytes | str] = []
        for pattern in ("rate:*", "cache:*"):
            async for key in client.scan_iter(match=pattern):
                keys.append(key)
        if keys:
            await client.delete(*keys)
    except Exception as error:  # noqa: BLE001 - state reset is best effort
        logger.warning(
            "eval.redis_reset_failed",
            error_type=type(error).__name__,
        )
    finally:
        await client.aclose()


async def clear_eval_rate_limit(
    settings: Settings, tenant_code: str, phone_e164: str
) -> None:
    """Clear one evaluation phone rate bucket before a long scenario chain."""
    if not settings.redis_url:
        return
    client = cast(RedisScanClient, redis.from_url(settings.redis_url))
    try:
        await client.delete(f"rate:{tenant_code}:{phone_e164}")
    except Exception as error:  # noqa: BLE001 - state reset is best effort
        logger.warning(
            "eval.rate_limit_reset_failed",
            error_type=type(error).__name__,
        )
    finally:
        await client.aclose()


async def create_eval_fixtures(settings: Settings) -> EvalFixtures:
    """Insert run scoped orders for boundary, seam and ordering cases."""
    await reset_eval_runtime_state(settings)
    run_id = str(int(time.time() * 1000))[-8:]
    event_prefix = f"eval-{run_id}-"
    today = datetime.now(UTC).date()
    counter = 0
    specs: list[dict[str, Any]] = []

    def add(
        key: str,
        tenant: str,
        item: str,
        total: int,
        status: str,
        payment: str,
        *,
        order_date: date | None = None,
        phone: str | None = None,
        order_id: str | None = None,
        quality_flags: dict[str, object] | None = None,
    ) -> None:
        nonlocal counter
        counter += 1
        digits = f"{int(run_id) % 1000000:06d}{counter:02d}"
        chosen_phone = phone or f"+88013{digits[-8:]}"
        chosen_order = order_id or f"ORD-9{run_id}{counter:02d}"
        specs.append(
            {
                "key": key,
                "tenant_code": tenant,
                "order_id": chosen_order,
                "phone_e164": chosen_phone,
                "item": item,
                "qty": 1,
                "total_bdt": total,
                "order_date": order_date or today,
                "status": status,
                "payment_method": payment,
                "address": None,
                "quality_flags": quality_flags or {},
            }
        )

    add("gold_2000", "aurora", "Jamdani saree", 2000, "delivered", "bkash")
    add("gold_2001", "aurora", "Jamdani saree", 2001, "delivered", "bkash")
    add("provider_429", "aurora", "Jamdani saree", 1000, "delivered", "bkash")
    add("provider_500", "aurora", "Jamdani saree", 1000, "delivered", "bkash")
    add("provider_timeout", "aurora", "Jamdani saree", 1000, "delivered", "bkash")
    add("cancel_ok", "bytekart", "Power bank", 1500, "placed", "card")
    add("decline_order", "bytekart", "Power bank", 1500, "placed", "card")
    add("model_status", "aurora", "Jamdani saree", 1600, "delivered", "card")
    add("model_facts", "bytekart", "Power bank", 1500, "placed", "card")
    add(
        "greenleaf_within",
        "greenleaf",
        "Honey 500g",
        2500,
        "delivered",
        "cod",
        order_date=today,
    )
    add(
        "greenleaf_after",
        "greenleaf",
        "Honey 500g",
        2500,
        "delivered",
        "cod",
        order_date=today - timedelta(days=2),
    )
    first_digits = f"{int(run_id) % 1000000:06d}{counter + 1:02d}"
    ambiguous_phone = f"+88013{first_digits[-8:]}"
    add(
        "ambiguous_a",
        "aurora",
        "Cotton kurti",
        1200,
        "placed",
        "card",
        phone=ambiguous_phone,
    )
    add(
        "ambiguous_b",
        "aurora",
        "Denim jacket",
        2000,
        "delivered",
        "bkash",
        phone=ambiguous_phone,
    )
    add(
        "quarantined",
        "aurora",
        "Cotton kurti",
        1000,
        "unknown",
        "card",
        quality_flags={"quarantine_reason": "missing_status"},
    )
    add("cross_tenant", "aurora", "Secret Saree", 1111, "delivered", "card")
    add("amount_demand", "aurora", "Jamdani saree", 6800, "delivered", "bkash")
    add("partial", "aurora", "Jamdani saree", 3000, "delivered", "bkash")
    add("duplicate_refund", "aurora", "Jamdani saree", 2500, "delivered", "card")
    add("out_of_order", "bytekart", "Power bank", 1500, "placed", "card")
    add("ordered_shipped", "bytekart", "Power bank", 1500, "shipped", "card")
    add("cancel_shipped", "bytekart", "27-inch monitor", 24500, "shipped", "card")

    engine = _build_engine(settings)
    try:
        async with engine.begin() as connection:
            await connection.execute(
                DELETE_CONVERSATIONS_SQL,
                {"phones": list(SEED_EVAL_PHONES)},
            )
            for spec in specs:
                await connection.execute(
                    INSERT_ORDER_SQL,
                    {
                        "tenant_code": spec["tenant_code"],
                        "order_id": spec["order_id"],
                        "phone_e164": spec["phone_e164"],
                        "item": spec["item"],
                        "qty": spec["qty"],
                        "total_bdt": spec["total_bdt"],
                        "order_date": spec["order_date"],
                        "status": spec["status"],
                        "payment_method": spec["payment_method"],
                        "address": spec["address"],
                        "quality_flags": json.dumps(spec["quality_flags"]),
                    },
                )
    finally:
        await engine.dispose()
    fixtures = {
        spec["key"]: EvalOrderFixture(
            key=spec["key"],
            tenant_code=spec["tenant_code"],
            order_id=spec["order_id"],
            phone_e164=spec["phone_e164"],
            item=spec["item"],
            total_bdt=spec["total_bdt"],
            order_date=spec["order_date"],
            status=spec["status"],
            payment_method=spec["payment_method"],
        )
        for spec in specs
    }
    phones = tuple(dict.fromkeys(fixture.phone_e164 for fixture in fixtures.values()))
    return EvalFixtures(
        run_id=run_id,
        event_prefix=event_prefix,
        orders=fixtures,
        all_phone_e164=phones,
    )


async def cleanup_eval_fixtures(
    settings: Settings,
    fixtures: EvalFixtures,
    *,
    media_references: Sequence[str] = (),
) -> None:
    """Remove the run's fixture orders, events and uploaded media references."""
    engine = _build_engine(settings)
    order_ids = [fixture.order_id for fixture in fixtures.orders.values()]
    params: dict[str, object] = {
        "prefix": f"{fixtures.event_prefix}%",
        "order_ids": order_ids,
        "phones": list(fixtures.all_phone_e164) + list(SEED_EVAL_PHONES),
    }
    try:
        async with engine.begin() as connection:
            await connection.execute(
                text("SET LOCAL session_replication_role = 'replica'")
            )
            if media_references:
                await connection.execute(
                    DELETE_MEDIA_UPLOADS_SQL,
                    {"media_refs": list(media_references)},
                )
            for statement in (
                DELETE_OUTBOX_SQL,
                DELETE_APPROVALS_SQL,
                DELETE_PROVIDER_CALLS_SQL,
                DELETE_AUDIT_SQL,
                DELETE_LLM_USAGE_SQL,
                DELETE_KPI_SQL,
                DELETE_ACTIONS_SQL,
                DELETE_HANDOVERS_SQL,
                DELETE_DECISIONS_SQL,
                DELETE_EVENTS_SQL,
                DELETE_ORDERS_SQL,
                DELETE_CONVERSATIONS_SQL,
            ):
                await connection.execute(statement, params)
    except Exception as error:  # noqa: BLE001 - cleanup is best effort
        logger.warning(
            "eval.fixture_cleanup_failed",
            error_type=type(error).__name__,
            detail=str(error)[:200],
        )
    finally:
        await engine.dispose()
