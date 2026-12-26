"""LLM usage persistence: one llm_usage row per call (FR-19, FR-23, ED-23).

Costs are Decimal from the pricing table, rounded at the record boundary.
The pipeline buffers call records in its message telemetry and flushes them
inside the decision transaction with the recorded decision id (ARCHITECTURE
Section 5 step 13). The standalone recorder remains for direct client use: a
usage write failure there must never break the reply path, so it reports
through the structured logger and moves on.
"""

from collections.abc import Sequence
from decimal import Decimal

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from src.domain.ports import CompletionResult, LlmUsageRecord
from src.observability import get_logger

INSERT_USAGE_SQL = text(
    """
    INSERT INTO llm_usage (decision_id, call_type, provider, model,
                           prompt_version, prompt_tokens, completion_tokens,
                           cached_tokens, cost_usd, latency_ms, ttft_ms, outcome)
    VALUES (:decision_id, :call_type, :provider, :model, :prompt_version,
            :prompt_tokens, :completion_tokens, :cached_tokens, :cost_usd,
            :latency_ms, :ttft_ms, :outcome)
    """
)

CALL_TYPE_BY_PROMPT_ID: dict[str, str] = {
    "lang-detector": "language",
    "intent-extractor": "intent",
    "reply-composer": "composer",
    "guardrail-classifier": "guardrail_in",
    "embedding": "embedding",
    "vision-item-check": "vision",
    "speech-transcribe": "speech",
}
"""Prompt id to the bounded llm_call_type enum; unknown ids fail loudly."""


def call_type_for_prompt(prompt_id: str) -> str:
    """Map a prompt id to its bounded llm_call_type (never guess)."""
    try:
        return CALL_TYPE_BY_PROMPT_ID[prompt_id]
    except KeyError as error:
        raise ValueError(
            f"unknown prompt id has no llm_call_type mapping: {prompt_id!r}"
        ) from error


async def record_pending_usage(
    connection: AsyncConnection,
    records: Sequence[LlmUsageRecord],
    decision_id: int,
) -> None:
    """Flush buffered call records in the decision transaction with its id."""
    for record in records:
        await connection.execute(
            INSERT_USAGE_SQL,
            {
                "decision_id": decision_id,
                "call_type": call_type_for_prompt(record.prompt_id),
                "provider": record.provider,
                "model": record.model,
                "prompt_version": record.prompt_version,
                "prompt_tokens": record.prompt_tokens,
                "completion_tokens": record.completion_tokens,
                "cached_tokens": record.cached_tokens,
                "cost_usd": record.cost_usd,
                "latency_ms": record.latency_ms,
                "ttft_ms": record.ttft_ms,
                "outcome": record.outcome,
            },
        )


class UsageRepository:
    """The standalone usage recorder implementation for direct client use."""

    def __init__(self, engine: AsyncEngine) -> None:
        """Bind the recorder to the process engine."""
        self._engine = engine
        self._logger = get_logger(__name__)

    async def record_usage(
        self,
        result: CompletionResult,
        prompt_version: str,
        cost_usd: Decimal,
        outcome: str,
        decision_id: int | None = None,
    ) -> None:
        """Persist one llm_usage row, never raising into the reply path."""
        try:
            async with self._engine.begin() as connection:
                await connection.execute(
                    INSERT_USAGE_SQL,
                    {
                        "decision_id": decision_id,
                        "call_type": call_type_for_prompt(result.prompt_id),
                        "provider": result.provider,
                        "model": result.model,
                        "prompt_version": prompt_version,
                        "prompt_tokens": result.prompt_tokens,
                        "completion_tokens": result.completion_tokens,
                        "cached_tokens": result.cached_tokens,
                        "cost_usd": cost_usd,
                        "latency_ms": result.latency_ms,
                        "ttft_ms": result.ttft_ms,
                        "outcome": outcome,
                    },
                )
        except Exception as error:  # noqa: BLE001 - usage must never break the reply
            self._logger.error(
                "llm_usage.record_failed",
                error_type=type(error).__name__,
                prompt_id=result.prompt_id,
            )
