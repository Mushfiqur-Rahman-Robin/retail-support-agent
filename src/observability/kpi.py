"""KPI message writer (kpi_messages table, FR-23, SPEC Section 15.3).

One row per processed event, written in the same transaction as the
decision and the conversation seq advance (ARCHITECTURE Section 5 step 13).
Duplicate replays add no row because the event already carries its KPI row.
"""

import json
from decimal import Decimal
from typing import Literal, cast

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from src.observability.telemetry import MessageTelemetry

INSERT_KPI_MESSAGE_SQL = text(
    """
    INSERT INTO kpi_messages (event_id, tenant_code, language, intent,
                              total_latency_ms, stages, actions, provider_calls,
                              retries, fallback_used, cache_hit, outcome,
                              cost_usd)
    VALUES (:event_id, :tenant_code, :language, :intent,
            :total_latency_ms, CAST(:stages AS jsonb), CAST(:actions AS jsonb),
            :provider_calls, :retries, :fallback_used, :cache_hit, :outcome,
            :cost_usd)
    """
)


class KpiMessageRecord(BaseModel):
    """Strict KPI row boundary model matching SPEC Section 6 columns."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    event_id: int = Field(ge=1)
    tenant_code: str = Field(min_length=1)
    language: Literal["bn", "banglish", "en"]
    intent: Literal[
        "order_status",
        "cancel",
        "address_change",
        "refund_request",
        "handover",
        "policy_question",
        "none",
    ]
    total_latency_ms: int = Field(ge=0)
    stages: dict[str, int]
    actions: list[dict[str, object]]
    provider_calls: int = Field(default=0, ge=0)
    retries: int = Field(default=0, ge=0)
    fallback_used: bool = False
    cache_hit: bool = False
    outcome: Literal[
        "answered",
        "clarified",
        "refused",
        "blocked",
        "handover",
        "quoted",
        "late_replay",
        "error",
    ]
    cost_usd: Decimal = Field(ge=Decimal("0"))


def build_kpi_record(
    *,
    event_id: int,
    tenant_code: str,
    language: str,
    intent: str,
    outcome: str,
    telemetry: MessageTelemetry,
) -> KpiMessageRecord:
    """Build one KPI record from the request telemetry collector."""
    return KpiMessageRecord(
        event_id=event_id,
        tenant_code=tenant_code,
        language=cast(Literal["bn", "banglish", "en"], language),
        intent=cast(
            Literal[
                "order_status",
                "cancel",
                "address_change",
                "refund_request",
                "handover",
                "policy_question",
                "none",
            ],
            intent,
        ),
        total_latency_ms=telemetry.elapsed_ms(),
        stages=dict(telemetry.stage_durations_ms),
        actions=list(telemetry.actions),
        provider_calls=telemetry.provider_calls,
        retries=telemetry.retries,
        fallback_used=telemetry.fallback_used,
        cache_hit=telemetry.cache_hit,
        outcome=cast(
            Literal[
                "answered",
                "clarified",
                "refused",
                "blocked",
                "handover",
                "quoted",
                "late_replay",
                "error",
            ],
            outcome,
        ),
        cost_usd=telemetry.cost_usd,
    )


class KpiWriter:
    """Write KPI rows through the decision transaction connection."""

    def __init__(self, connection: AsyncConnection) -> None:
        """Bind the writer to the current transaction connection."""
        self._connection = connection

    async def record(self, record: KpiMessageRecord) -> None:
        """Insert one kpi_messages row."""
        await self._connection.execute(
            INSERT_KPI_MESSAGE_SQL,
            {
                "event_id": record.event_id,
                "tenant_code": record.tenant_code,
                "language": record.language,
                "intent": record.intent,
                "total_latency_ms": record.total_latency_ms,
                "stages": json.dumps(record.stages),
                "actions": json.dumps(record.actions),
                "provider_calls": record.provider_calls,
                "retries": record.retries,
                "fallback_used": record.fallback_used,
                "cache_hit": record.cache_hit,
                "outcome": record.outcome,
                "cost_usd": record.cost_usd,
            },
        )
