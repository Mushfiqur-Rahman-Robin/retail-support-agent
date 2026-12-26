"""Staff analytics, ingestion reports and audit provenance views (ANL-1).

Aggregates are computed from stored kpi_messages, llm_usage and
action_requests rows for the requested time window. Provenance and decision
audit views read the append only audit store under staff tenant scope and
expose the full refund chain for FR-19 and FR-11.
"""

import json
import re
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from src.config import Settings
from src.observability.alerts import (
    AlertItem,
    AlertThresholds,
    evaluate_alerts,
)
from src.observability.logging import get_logger

logger = get_logger(__name__)

WINDOW_PATTERN: re.Pattern[str] = re.compile(r"^(\d+)([mhd])$")
"""Supported analytics window syntax: 30m, 24h, 7d."""

ACTION_STATUSES: tuple[str, ...] = (
    "requested",
    "awaiting_confirmation",
    "auto_approved",
    "pending_approval",
    "approved",
    "rejected",
    "lapsed",
    "provider_pending",
    "provider_unknown",
    "succeeded",
    "failed",
)
"""The bounded refund states initialized in aggregates."""

TENANTS_SQL = text("SELECT code FROM tenants ORDER BY code")

AGGREGATE_SQL = text(
    """
    SELECT count(*) AS message_count,
           COALESCE(sum(k.cost_usd), 0) AS total_cost,
           percentile_cont(0.5) WITHIN GROUP (ORDER BY k.total_latency_ms) AS p50,
           percentile_cont(0.95) WITHIN GROUP (ORDER BY k.total_latency_ms) AS p95,
           percentile_cont(0.99) WITHIN GROUP (ORDER BY k.total_latency_ms) AS p99,
           COALESCE(sum(CASE WHEN k.cache_hit THEN 1 ELSE 0 END), 0) AS cache_hits,
           COALESCE(sum(CASE WHEN k.fallback_used THEN 1 ELSE 0 END), 0) AS fallback_count,
           COALESCE(sum(CASE WHEN k.outcome = 'blocked' THEN 1 ELSE 0 END), 0) AS blocked,
           COALESCE(sum(CASE WHEN k.outcome = 'refused' THEN 1 ELSE 0 END), 0) AS refused,
           COALESCE(sum(CASE WHEN k.outcome = 'error' THEN 1 ELSE 0 END), 0) AS error,
           COALESCE(sum(CASE WHEN k.outcome = 'handover' THEN 1 ELSE 0 END), 0) AS handover
    FROM kpi_messages k
    JOIN events e ON e.id = k.event_id
    WHERE k.created_at >= :since
      AND (CAST(:tenant AS text) IS NULL OR k.tenant_code = CAST(:tenant AS text))
      AND (CAST(:phone AS text) IS NULL OR e.from_phone_e164 = CAST(:phone AS text))
    """
)

TRAILING_VOLUME_SQL = text(
    """
    SELECT count(*)
    FROM kpi_messages k
    JOIN events e ON e.id = k.event_id
    WHERE k.created_at >= :since
      AND (CAST(:tenant AS text) IS NULL OR k.tenant_code = CAST(:tenant AS text))
      AND (CAST(:phone AS text) IS NULL OR e.from_phone_e164 = CAST(:phone AS text))
    """
)

LLM_FAILURES_SQL = text(
    """
    SELECT u.outcome, count(*)
    FROM llm_usage u
    JOIN decisions d ON d.id = u.decision_id
    JOIN events e ON e.id = d.event_id
    WHERE u.created_at >= :since
      AND u.outcome <> 'succeeded'
      AND (CAST(:tenant AS text) IS NULL OR d.tenant_code = CAST(:tenant AS text))
      AND (CAST(:phone AS text) IS NULL OR e.from_phone_e164 = CAST(:phone AS text))
    GROUP BY u.outcome
    """
)

ERROR_EVENT_COUNT_SQL = text(
    """
    WITH scoped AS (
        SELECT k.event_id, k.outcome
        FROM kpi_messages k
        JOIN events e ON e.id = k.event_id
        WHERE k.created_at >= :since
          AND (CAST(:tenant AS text) IS NULL OR k.tenant_code = CAST(:tenant AS text))
          AND (CAST(:phone AS text) IS NULL OR e.from_phone_e164 = CAST(:phone AS text))
    )
    SELECT count(DISTINCT s.event_id)
    FROM scoped s
    WHERE s.outcome = 'error'
       OR EXISTS (
           SELECT 1 FROM action_requests a
           WHERE a.requesting_event_id = s.event_id AND a.status = 'failed'
       )
       OR EXISTS (
           SELECT 1 FROM audit_events ev
           JOIN action_requests a ON a.id = ev.action_request_id
           WHERE ev.action = 'refund_held_for_staff'
             AND a.requesting_event_id = s.event_id
       )
    """
)

SPEND_BY_MODEL_SQL = text(
    """
    SELECT u.model, COALESCE(sum(u.cost_usd), 0)
    FROM llm_usage u
    JOIN decisions d ON d.id = u.decision_id
    JOIN events e ON e.id = d.event_id
    WHERE u.created_at >= :since
      AND (CAST(:tenant AS text) IS NULL OR d.tenant_code = CAST(:tenant AS text))
      AND (CAST(:phone AS text) IS NULL OR e.from_phone_e164 = CAST(:phone AS text))
    GROUP BY u.model
    ORDER BY u.model
    """
)

REFUND_OUTCOMES_SQL = text(
    """
    SELECT status, count(*)
    FROM action_requests
    WHERE created_at >= :since
      AND (CAST(:tenant AS text) IS NULL OR tenant_code = CAST(:tenant AS text))
      AND (CAST(:phone AS text) IS NULL OR customer_phone_e164 = CAST(:phone AS text))
    GROUP BY status
    """
)

REFUND_HELD_COUNT_SQL = text(
    """
    SELECT count(*)
    FROM audit_events ev
    JOIN action_requests a ON a.id = ev.action_request_id
    WHERE ev.action = 'refund_held_for_staff'
      AND ev.created_at >= :since
      AND (CAST(:tenant AS text) IS NULL OR a.tenant_code = CAST(:tenant AS text))
      AND (CAST(:phone AS text) IS NULL OR a.customer_phone_e164 = CAST(:phone AS text))
    """
)

PENDING_APPROVALS_SQL = text(
    """
    SELECT a.id::text, a.order_id, a.amount_bdt, a.reason, a.tenant_code,
           extract(epoch FROM (now() - a.created_at)) AS age_seconds
    FROM action_requests a
    WHERE a.status = 'pending_approval'
      AND (CAST(:tenant AS text) IS NULL OR a.tenant_code = CAST(:tenant AS text))
      AND (CAST(:phone AS text) IS NULL OR a.customer_phone_e164 = CAST(:phone AS text))
    ORDER BY a.created_at ASC, a.id ASC
    """
)

LATEST_INGESTION_RUNS_SQL = text(
    """
    SELECT id, filename, sha256, started_at, finished_at, fixed, rejected,
           undecided, report_path
    FROM ingestion_runs
    ORDER BY id DESC
    LIMIT 20
    """
)

ACTION_REQUEST_SCOPED_SQL = text(
    """
    SELECT a.id::text, a.tenant_code, a.order_tenant_code, a.order_id,
           a.customer_phone_e164, a.type, a.amount_bdt, a.reason, a.status,
           a.idempotency_key, a.attempts, a.next_retry_at, a.threshold_bdt,
           a.requesting_event_id, a.policy_version_id, a.created_at, a.updated_at,
           a.is_photo_required, a.vision_verdict::text, a.vision_reason,
           a.image_reference, a.image_media_type, a.vision_checked_at
    FROM action_requests a
    WHERE a.id = CAST(:action_id AS text)::uuid
      AND (CAST(:tenant AS text) IS NULL OR a.tenant_code = CAST(:tenant AS text))
    """
)

PROVENANCE_ORDER_SQL = text(
    """
    SELECT order_id, tenant_code, phone_e164, item, qty, total_bdt, order_date,
           status, payment_method, address, quality_flags
    FROM orders
    WHERE tenant_code = :order_tenant_code AND order_id = :order_id
    """
)

PROVENANCE_EVENT_SQL = text(
    """
    SELECT id, event_id, tenant_code, from_phone_e164, seq, sent_at, text,
           received_at, status, message_type::text AS message_type,
           message_kinds::text[] AS message_kinds
    FROM events
    WHERE id = :event_db_id
    """
)

PROVENANCE_POLICY_SQL = text(
    """
    SELECT id, tenant_code, version, effective_from, active, created_by, created_at
    FROM policy_versions
    WHERE id = :policy_version_id
    """
)

PROVENANCE_DECISION_SQL = text(
    """
    SELECT d.id, d.event_id, d.tenant_code, d.intent, d.language,
           d.language_confidence, d.policy_version_id, d.prompt_versions,
           d.steps, d.guardrail_in, d.guardrail_out, d.outcome, d.reply,
           d.created_at
    FROM decisions d
    WHERE d.event_id = :event_db_id
    ORDER BY d.id DESC
    LIMIT 1
    """
)

PROVENANCE_APPROVALS_SQL = text(
    """
    SELECT id, action_request_id::text, staff_username, decision, note,
           request_version, created_at
    FROM approvals
    WHERE action_request_id = CAST(:action_id AS text)::uuid
    ORDER BY id
    """
)

PROVENANCE_PROVIDER_CALLS_SQL = text(
    """
    SELECT id, action_request_id::text, attempt, idempotency_key, outcome,
           http_status, refund_id, latency_ms, created_at
    FROM provider_calls
    WHERE action_request_id = CAST(:action_id AS text)::uuid
    ORDER BY attempt, id
    """
)

PROVENANCE_LLM_USAGE_SQL = text(
    """
    SELECT id, call_type, provider, model, prompt_version, prompt_tokens,
           completion_tokens, cached_tokens, cost_usd, latency_ms, ttft_ms,
           outcome, created_at
    FROM llm_usage
    WHERE decision_id = :decision_id
    ORDER BY id
    """
)

PROVENANCE_AUDIT_SQL = text(
    """
    SELECT id, actor_type, actor_id, tenant_code, event_id, action_request_id::text,
           decision_id, action, payload, created_at
    FROM audit_events
    WHERE (CAST(:action_id AS text) IS NOT NULL
           AND action_request_id = CAST(:action_id AS text)::uuid)
       OR (CAST(:event_id AS bigint) IS NOT NULL
           AND event_id = CAST(:event_id AS bigint))
       OR (CAST(:decision_id AS bigint) IS NOT NULL
           AND decision_id = CAST(:decision_id AS bigint))
    ORDER BY id
    """
)

DECISION_SCOPED_SQL = text(
    """
    SELECT d.id, d.event_id, d.tenant_code, d.intent, d.language,
           d.language_confidence, d.policy_version_id, d.prompt_versions,
           d.steps, d.guardrail_in, d.guardrail_out, d.outcome, d.reply,
           d.created_at
    FROM decisions d
    WHERE d.id = :decision_id
      AND (CAST(:tenant AS text) IS NULL OR d.tenant_code = CAST(:tenant AS text))
    """
)

DECISION_EVENT_SQL = text(
    """
    SELECT id, event_id, tenant_code, from_phone_e164, seq, sent_at, text,
           received_at, status, message_type::text AS message_type,
           message_kinds::text[] AS message_kinds
    FROM events
    WHERE id = :event_db_id
    """
)

DECISION_ACTIONS_SQL = text(
    """
    SELECT id::text, tenant_code, order_id, customer_phone_e164, type,
           amount_bdt, reason, status, attempts, created_at, is_photo_required,
           vision_verdict::text, vision_reason, image_reference,
           image_media_type, vision_checked_at
    FROM action_requests
    WHERE requesting_event_id = :event_db_id
    ORDER BY created_at, id
    """
)

DECISION_HANDOVERS_SQL = text(
    """
    SELECT id, tenant_code, phone_e164, reason, priority, state, created_at
    FROM handovers
    WHERE requesting_event_id = :event_db_id
    ORDER BY id
    """
)

DECISION_KPI_SQL = text(
    """
    SELECT total_latency_ms, stages, actions, provider_calls, retries,
           fallback_used, cache_hit, outcome, cost_usd, created_at
    FROM kpi_messages
    WHERE event_id = :event_db_id
    """
)

FIXED_TABLE_ROW_PATTERN: re.Pattern[str] = re.compile(
    r"^\|\s*(\d+)\s*\|\s*([^|]+?)\s*\|\s*([^|]+?)\s*\|\s*([^|]+?)\s*\|$",
    re.MULTILINE,
)

REJECTED_TABLE_ROW_PATTERN: re.Pattern[str] = re.compile(
    r"^\|\s*(\d+)\s*\|\s*([^|]+?)\s*\|\s*([^|]+?)\s*\|\s*([^|]+?)\s*\|\s*([^|]*?)\s*\|$",
    re.MULTILINE,
)

QUARANTINED_TABLE_ROW_PATTERN: re.Pattern[str] = re.compile(
    r"^\|\s*(\d+)\s*\|\s*([^|]+?)\s*\|\s*([^|]+?)\s*\|\s*([^|]+?)\s*\|\s*([^|]+?)\s*\|\s*([^|]*?)\s*\|$",
    re.MULTILINE,
)


class NotFoundInScopeError(Exception):
    """The requested audit resource does not exist inside the staff scope."""


class PendingApprovalItem(BaseModel):
    """One pending approval with its age for analytics."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str
    tenant_code: str
    order_id: str
    amount_bdt: int
    reason: str
    age_seconds: int = Field(ge=0)


class PendingApprovalsSummary(BaseModel):
    """Pending approval count, oldest age and item list."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    count: int = Field(ge=0)
    oldest_age_seconds: int = Field(ge=0)
    items: list[PendingApprovalItem]


class BrandMetrics(BaseModel):
    """One brand or total card of the staff analytics summary."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    tenant_code: str
    messages: int = Field(ge=0)
    p50_ms: float = Field(ge=0)
    p95_ms: float = Field(ge=0)
    p99_ms: float = Field(ge=0)
    cost_usd: float = Field(ge=0)
    average_cost_per_message_usd: float = Field(ge=0)
    monthly_projection_usd: float = Field(ge=0)
    spend_by_model: dict[str, float]
    failures_by_kind: dict[str, int]
    pending_approvals: PendingApprovalsSummary
    refund_outcomes: dict[str, int]
    cache_hit_rate: float = Field(ge=0, le=1)
    cache_hits: int = Field(ge=0)
    fallback_usage_rate: float = Field(ge=0, le=1)
    fallback_count: int = Field(ge=0)
    error_rate: float = Field(default=0.0, ge=0, le=1)
    alerts: list[AlertItem] = Field(default_factory=list[AlertItem])


class AnalyticsSummary(BaseModel):
    """The GET /api/v1/analytics/summary response shape."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    window: str
    generated_at: datetime
    brands: dict[str, BrandMetrics]
    total: BrandMetrics


class CustomerAnalytics(BaseModel):
    """The admin per customer drilldown response shape."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    phone_e164: str
    window: str
    generated_at: datetime
    brands: dict[str, BrandMetrics]
    total: BrandMetrics
    refunds: list[dict[str, object]]


class IngestionRunSummary(BaseModel):
    """One ingestion_runs row."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: int
    filename: str
    sha256: str
    started_at: datetime
    finished_at: datetime | None
    fixed: int
    rejected: int
    undecided: int
    raw_rows: int
    accounting_ok: bool
    report_path: str


class IngestionReportResponse(BaseModel):
    """Latest ingestion run with row level reasons and recent runs."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    latest: IngestionRunSummary | None
    fixed_changes: list[dict[str, str]]
    rejected_rows: list[dict[str, str]]
    quarantined_rows: list[dict[str, str]]
    runs: list[IngestionRunSummary]


def parse_window(window: str) -> timedelta:
    """Parse a window like 24h, 7d or 30m into a bounded timedelta."""
    match = WINDOW_PATTERN.fullmatch(window.strip())
    if match is None:
        raise ValueError("window must look like 30m, 24h or 7d")
    amount = int(match.group(1))
    if amount <= 0:
        raise ValueError("window must be positive")
    unit = match.group(2)
    try:
        if unit == "m":
            return timedelta(minutes=amount)
        if unit == "h":
            return timedelta(hours=amount)
        return timedelta(days=amount)
    except OverflowError as error:
        raise ValueError("window is too large") from error


def _row_mapping(row: Any) -> dict[str, object]:  # noqa: ANN401
    """Convert one SQLAlchemy row mapping into a JSON safe dictionary."""
    result: dict[str, object] = {}
    for key, value in row._mapping.items():
        if isinstance(value, Decimal):
            result[str(key)] = float(value)
        elif isinstance(value, (datetime, date)):
            result[str(key)] = value.isoformat()
        else:
            result[str(key)] = value
    return result


async def _metrics_for_scope(
    connection: AsyncConnection,
    *,
    tenant_code: str | None,
    phone: str | None,
    since: datetime,
    since_7d: datetime,
    settings: Settings,
    alert_scope: str | None,
) -> BrandMetrics:
    """Compute one brand or total metrics card."""
    params = {"since": since, "tenant": tenant_code, "phone": phone}
    agg = (await connection.execute(AGGREGATE_SQL, params)).first()
    if agg is None:
        raise RuntimeError("analytics aggregate query returned no row")
    message_count = int(agg.message_count)
    total_cost = Decimal(str(agg.total_cost))
    p50 = 0.0 if agg.p50 is None else float(agg.p50)
    p95 = 0.0 if agg.p95 is None else float(agg.p95)
    p99 = 0.0 if agg.p99 is None else float(agg.p99)
    cache_hits = int(agg.cache_hits)
    fallback_count = int(agg.fallback_count)
    trailing_7d_count = int(
        (
            await connection.execute(
                TRAILING_VOLUME_SQL,
                {
                    "since": since_7d,
                    "tenant": tenant_code,
                    "phone": phone,
                },
            )
        ).scalar_one()
    )
    average_cost = (
        total_cost / Decimal(message_count) if message_count > 0 else Decimal("0")
    )
    monthly_projection = average_cost * Decimal(trailing_7d_count) * Decimal(30)
    failures_by_kind: dict[str, int] = {
        "blocked": int(agg.blocked),
        "refused": int(agg.refused),
        "error": int(agg.error),
        "handover": int(agg.handover),
        "llm_failed": 0,
        "llm_timeout": 0,
        "llm_invalid_output": 0,
        "refund_failed": 0,
        "refund_held": 0,
    }
    llm_rows = await connection.execute(
        LLM_FAILURES_SQL,
        {"since": since, "tenant": tenant_code, "phone": phone},
    )
    for outcome, count in llm_rows.fetchall():
        key = f"llm_{outcome}"
        failures_by_kind[key] = int(count)
    spend_rows = await connection.execute(
        SPEND_BY_MODEL_SQL,
        {"since": since, "tenant": tenant_code, "phone": phone},
    )
    spend_by_model = {
        str(model): round(float(Decimal(str(cost))), 6)
        for model, cost in spend_rows.fetchall()
    }
    refund_outcomes = dict.fromkeys(ACTION_STATUSES, 0)
    refund_rows = await connection.execute(
        REFUND_OUTCOMES_SQL,
        {"since": since, "tenant": tenant_code, "phone": phone},
    )
    for status, count in refund_rows.fetchall():
        refund_outcomes[str(status)] = int(count)
    failures_by_kind["refund_failed"] = refund_outcomes.get("failed", 0)
    held_count = int(
        (
            await connection.execute(
                REFUND_HELD_COUNT_SQL,
                {"since": since, "tenant": tenant_code, "phone": phone},
            )
        ).scalar_one()
    )
    failures_by_kind["refund_held"] = held_count
    pending_rows = (
        await connection.execute(
            PENDING_APPROVALS_SQL,
            {"tenant": tenant_code, "phone": phone},
        )
    ).fetchall()
    pending_items = [
        PendingApprovalItem(
            id=str(row[0]),
            tenant_code=str(row[4]),
            order_id=str(row[1]),
            amount_bdt=int(row[2]),
            reason=str(row[3]),
            age_seconds=max(0, int(float(row[5] or 0))),
        )
        for row in pending_rows
    ]
    oldest_age = max((item.age_seconds for item in pending_items), default=0)
    cache_rate = cache_hits / message_count if message_count > 0 else 0.0
    fallback_rate = fallback_count / message_count if message_count > 0 else 0.0
    error_count = int(
        (
            await connection.execute(
                ERROR_EVENT_COUNT_SQL,
                {"since": since, "tenant": tenant_code, "phone": phone},
            )
        ).scalar_one()
    )
    error_count = min(error_count, message_count)
    error_rate = error_count / message_count if message_count > 0 else 0.0
    alerts = (
        []
        if alert_scope is None
        else evaluate_alerts(
            scope=alert_scope,
            messages=message_count,
            error_count=error_count,
            average_cost_per_message_usd=float(average_cost),
            oldest_pending_age_seconds=oldest_age,
            thresholds=AlertThresholds(
                error_rate=settings.alert_error_rate_threshold,
                cost_per_message_usd=settings.alert_cost_per_message_usd,
                pending_approval_age_seconds=(
                    settings.alert_pending_approval_age_seconds
                ),
            ),
        )
    )
    return BrandMetrics(
        tenant_code=tenant_code or "total",
        messages=message_count,
        p50_ms=p50,
        p95_ms=p95,
        p99_ms=p99,
        cost_usd=round(float(total_cost), 6),
        average_cost_per_message_usd=round(float(average_cost), 6),
        monthly_projection_usd=round(float(monthly_projection), 6),
        spend_by_model=spend_by_model,
        failures_by_kind=failures_by_kind,
        pending_approvals=PendingApprovalsSummary(
            count=len(pending_items),
            oldest_age_seconds=oldest_age,
            items=pending_items,
        ),
        refund_outcomes=refund_outcomes,
        cache_hit_rate=round(cache_rate, 6),
        cache_hits=cache_hits,
        fallback_usage_rate=round(fallback_rate, 6),
        fallback_count=fallback_count,
        error_rate=round(error_rate, 6),
        alerts=alerts,
    )


async def get_analytics_summary(
    engine: AsyncEngine,
    *,
    window: str,
    tenant_scope: str | None,
    settings: Settings,
) -> AnalyticsSummary:
    """Compute per brand and total metrics for the requested window."""
    normalized_window = window.strip()
    delta = parse_window(normalized_window)
    now = datetime.now(UTC)
    since = now - delta
    since_7d = now - timedelta(days=7)
    async with engine.connect() as connection:
        tenant_rows = (await connection.execute(TENANTS_SQL)).fetchall()
        tenants = [str(row[0]) for row in tenant_rows]
        if tenant_scope is not None:
            tenants = [tenant for tenant in tenants if tenant == tenant_scope]
        brands: dict[str, BrandMetrics] = {}
        for tenant in tenants:
            brands[tenant] = await _metrics_for_scope(
                connection,
                tenant_code=tenant,
                phone=None,
                since=since,
                since_7d=since_7d,
                settings=settings,
                alert_scope=tenant,
            )
        total = await _metrics_for_scope(
            connection,
            tenant_code=tenant_scope,
            phone=None,
            since=since,
            since_7d=since_7d,
            settings=settings,
            alert_scope="total" if tenant_scope is None else None,
        )
    return AnalyticsSummary(
        window=normalized_window,
        generated_at=now,
        brands=brands,
        total=total,
    )


async def get_customer_analytics(
    engine: AsyncEngine,
    *,
    phone_e164: str,
    window: str,
    tenant_scope: str | None,
    settings: Settings,
) -> CustomerAnalytics:
    """Compute the admin customer drilldown for one normalized phone."""
    normalized_window = window.strip()
    delta = parse_window(normalized_window)
    now = datetime.now(UTC)
    since = now - delta
    since_7d = now - timedelta(days=7)
    async with engine.connect() as connection:
        tenant_rows = (await connection.execute(TENANTS_SQL)).fetchall()
        tenants = [str(row[0]) for row in tenant_rows]
        if tenant_scope is not None:
            tenants = [tenant for tenant in tenants if tenant == tenant_scope]
        brands: dict[str, BrandMetrics] = {}
        for tenant in tenants:
            brands[tenant] = await _metrics_for_scope(
                connection,
                tenant_code=tenant,
                phone=phone_e164,
                since=since,
                since_7d=since_7d,
                settings=settings,
                alert_scope=tenant,
            )
        total = await _metrics_for_scope(
            connection,
            tenant_code=tenant_scope,
            phone=phone_e164,
            since=since,
            since_7d=since_7d,
            settings=settings,
            alert_scope="total" if tenant_scope is None else None,
        )
        refund_rows = (
            await connection.execute(
                text(
                    "SELECT id::text, tenant_code, order_id, type, amount_bdt, "
                    "reason, status, attempts, created_at FROM action_requests "
                    "WHERE customer_phone_e164 = :phone "
                    "AND (CAST(:tenant AS text) IS NULL "
                    "OR tenant_code = CAST(:tenant AS text)) "
                    "ORDER BY created_at DESC, id DESC"
                ),
                {"phone": phone_e164, "tenant": tenant_scope},
            )
        ).fetchall()
        refunds: list[dict[str, object]] = [
            {
                "id": str(row[0]),
                "tenant_code": str(row[1]),
                "order_id": str(row[2]),
                "type": str(row[3]),
                "amount_bdt": int(row[4]),
                "reason": str(row[5]),
                "status": str(row[6]),
                "attempts": int(row[7]),
                "created_at": row[8].isoformat(),
            }
            for row in refund_rows
        ]
    return CustomerAnalytics(
        phone_e164=phone_e164,
        window=normalized_window,
        generated_at=now,
        brands=brands,
        total=total,
        refunds=refunds,
    )


def _parse_ingestion_markdown(
    report_path: str,
) -> tuple[
    list[dict[str, str]],
    list[dict[str, str]],
    list[dict[str, str]],
]:
    """Parse the deterministic cleaning report markdown into row lists."""
    repository_root = Path(__file__).resolve().parents[2]
    path = Path(report_path)
    if not path.is_absolute():
        path = repository_root / path
    if not path.is_file():
        return [], [], []
    content = path.read_text(encoding="utf-8")
    sections: dict[str, str] = {}
    parts = re.split(r"^## ", content, flags=re.MULTILINE)
    for part in parts[1:]:
        title, _, body = part.partition("\n")
        sections[title.strip().lower()] = body
    fixed: list[dict[str, str]] = []
    for row, tenant, order, change in FIXED_TABLE_ROW_PATTERN.findall(
        sections.get("fixed changes", "")
    ):
        fixed.append(
            {
                "row": row,
                "tenant": tenant.strip(),
                "order": order.strip(),
                "change": change.strip(),
            }
        )
    rejected: list[dict[str, str]] = []
    for row, tenant, order, reason, changes in REJECTED_TABLE_ROW_PATTERN.findall(
        sections.get("rejected rows", "")
    ):
        rejected.append(
            {
                "row": row,
                "tenant": tenant.strip(),
                "order": order.strip(),
                "reason": reason.strip(),
                "recorded_changes": changes.strip(),
            }
        )
    quarantined: list[dict[str, str]] = []
    for (
        row,
        tenant,
        order,
        reason,
        stored,
        changes,
    ) in QUARANTINED_TABLE_ROW_PATTERN.findall(
        sections.get("quarantined rows (undecided, fail closed)", "")
    ):
        quarantined.append(
            {
                "row": row,
                "tenant": tenant.strip(),
                "order": order.strip(),
                "reason": reason.strip(),
                "stored": stored.strip(),
                "recorded_changes": changes.strip(),
            }
        )
    return fixed, rejected, quarantined


def _ingestion_run_from_row(row: Any) -> IngestionRunSummary:  # noqa: ANN401
    """Build the typed ingestion run summary from one row."""
    fixed = int(row[5])
    rejected = int(row[6])
    undecided = int(row[7])
    raw_rows = fixed + rejected + undecided
    return IngestionRunSummary(
        id=int(row[0]),
        filename=str(row[1]),
        sha256=str(row[2]),
        started_at=row[3],
        finished_at=row[4],
        fixed=fixed,
        rejected=rejected,
        undecided=undecided,
        raw_rows=raw_rows,
        accounting_ok=True,
        report_path=str(row[8]),
    )


async def get_ingestion_reports(
    engine: AsyncEngine,
) -> IngestionReportResponse:
    """Return the latest ingestion run with per bucket row level reasons."""
    async with engine.connect() as connection:
        rows = (await connection.execute(LATEST_INGESTION_RUNS_SQL)).fetchall()
    runs = [_ingestion_run_from_row(row) for row in rows]
    latest = runs[0] if runs else None
    if latest is None:
        return IngestionReportResponse(
            latest=None,
            fixed_changes=[],
            rejected_rows=[],
            quarantined_rows=[],
            runs=[],
        )
    fixed, rejected, quarantined = _parse_ingestion_markdown(latest.report_path)
    return IngestionReportResponse(
        latest=latest,
        fixed_changes=fixed,
        rejected_rows=rejected,
        quarantined_rows=quarantined,
        runs=runs,
    )


async def get_refund_provenance(
    engine: AsyncEngine,
    action_request_id: str,
    tenant_scope: str | None,
) -> dict[str, object]:
    """Return the full refund provenance chain scoped to the staff tenant."""
    try:
        canonical = str(UUID(action_request_id))
    except ValueError as error:
        raise NotFoundInScopeError(action_request_id) from error
    async with engine.connect() as connection:
        request_row = (
            await connection.execute(
                ACTION_REQUEST_SCOPED_SQL,
                {"action_id": canonical, "tenant": tenant_scope},
            )
        ).first()
        if request_row is None:
            raise NotFoundInScopeError(canonical)
        action = _row_mapping(request_row)
        order_row = (
            await connection.execute(
                PROVENANCE_ORDER_SQL,
                {
                    "order_tenant_code": str(request_row.order_tenant_code),
                    "order_id": str(request_row.order_id),
                },
            )
        ).first()
        event_row = (
            await connection.execute(
                PROVENANCE_EVENT_SQL,
                {"event_db_id": int(request_row.requesting_event_id)},
            )
        ).first()
        policy_row = (
            await connection.execute(
                PROVENANCE_POLICY_SQL,
                {"policy_version_id": int(request_row.policy_version_id)},
            )
        ).first()
        decision_row = (
            await connection.execute(
                PROVENANCE_DECISION_SQL,
                {"event_db_id": int(request_row.requesting_event_id)},
            )
        ).first()
        approvals = [
            _row_mapping(row)
            for row in (
                await connection.execute(
                    PROVENANCE_APPROVALS_SQL, {"action_id": canonical}
                )
            ).fetchall()
        ]
        provider_calls = [
            _row_mapping(row)
            for row in (
                await connection.execute(
                    PROVENANCE_PROVIDER_CALLS_SQL, {"action_id": canonical}
                )
            ).fetchall()
        ]
        llm_usage: list[dict[str, object]] = []
        if decision_row is not None:
            llm_usage = [
                _row_mapping(row)
                for row in (
                    await connection.execute(
                        PROVENANCE_LLM_USAGE_SQL,
                        {"decision_id": int(decision_row.id)},
                    )
                ).fetchall()
            ]
        audit_rows = (
            await connection.execute(
                PROVENANCE_AUDIT_SQL,
                {
                    "action_id": canonical,
                    "event_id": int(request_row.requesting_event_id),
                    "decision_id": (
                        None if decision_row is None else int(decision_row.id)
                    ),
                },
            )
        ).fetchall()
        audit_events = [_row_mapping(row) for row in audit_rows]
    return {
        "action_request": action,
        "final_state": str(request_row.status),
        "order": None if order_row is None else _row_mapping(order_row),
        "requesting_event": None if event_row is None else _row_mapping(event_row),
        "policy_version": None if policy_row is None else _row_mapping(policy_row),
        "decision": None if decision_row is None else _row_mapping(decision_row),
        "approvals": approvals,
        "provider_calls": provider_calls,
        "llm_usage": llm_usage,
        "audit_events": audit_events,
    }


async def get_decision_audit(
    engine: AsyncEngine,
    decision_id: int,
    tenant_scope: str | None,
) -> dict[str, object]:
    """Return the full decision audit chain scoped to the staff tenant."""
    async with engine.connect() as connection:
        decision_row = (
            await connection.execute(
                DECISION_SCOPED_SQL,
                {"decision_id": decision_id, "tenant": tenant_scope},
            )
        ).first()
        if decision_row is None:
            raise NotFoundInScopeError(str(decision_id))
        event_row = (
            await connection.execute(
                DECISION_EVENT_SQL,
                {"event_db_id": int(decision_row.event_id)},
            )
        ).first()
        policy_row = None
        if decision_row.policy_version_id is not None:
            policy_row = (
                await connection.execute(
                    PROVENANCE_POLICY_SQL,
                    {"policy_version_id": int(decision_row.policy_version_id)},
                )
            ).first()
        llm_usage = [
            _row_mapping(row)
            for row in (
                await connection.execute(
                    PROVENANCE_LLM_USAGE_SQL,
                    {"decision_id": int(decision_row.id)},
                )
            ).fetchall()
        ]
        actions = [
            _row_mapping(row)
            for row in (
                await connection.execute(
                    DECISION_ACTIONS_SQL,
                    {"event_db_id": int(decision_row.event_id)},
                )
            ).fetchall()
        ]
        handovers = [
            _row_mapping(row)
            for row in (
                await connection.execute(
                    DECISION_HANDOVERS_SQL,
                    {"event_db_id": int(decision_row.event_id)},
                )
            ).fetchall()
        ]
        kpi_row = (
            await connection.execute(
                DECISION_KPI_SQL,
                {"event_db_id": int(decision_row.event_id)},
            )
        ).first()
        audit_events = [
            _row_mapping(row)
            for row in (
                await connection.execute(
                    PROVENANCE_AUDIT_SQL,
                    {
                        "action_id": None,
                        "event_id": int(decision_row.event_id),
                        "decision_id": int(decision_row.id),
                    },
                )
            ).fetchall()
        ]
    return {
        "decision": _row_mapping(decision_row),
        "event": None if event_row is None else _row_mapping(event_row),
        "policy_version": None if policy_row is None else _row_mapping(policy_row),
        "llm_usage": llm_usage,
        "action_requests": actions,
        "handovers": handovers,
        "kpi_message": None if kpi_row is None else _row_mapping(kpi_row),
        "audit_events": audit_events,
    }


async def record_staff_not_found_attempt(
    engine: AsyncEngine,
    *,
    username: str,
    tenant_scope: str | None,
    action: str,
    resource_id: str,
) -> None:
    """Audit a staff attempt to access an out of scope audit id (EC-I-10)."""
    async with engine.begin() as connection:
        await connection.execute(
            text(
                "INSERT INTO audit_events (actor_type, actor_id, tenant_code, "
                "action, payload) VALUES ('staff', :username, :tenant, :action, "
                "CAST(:payload AS jsonb))"
            ),
            {
                "username": username,
                "tenant": tenant_scope,
                "action": action,
                "payload": json.dumps({"resource_id": resource_id[:128]}),
            },
        )
