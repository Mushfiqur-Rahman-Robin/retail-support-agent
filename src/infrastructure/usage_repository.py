"""LLM usage persistence: one llm_usage row per call (FR-19, FR-23, ED-23).

Costs are Decimal from the pricing table, rounded at the record boundary.
Rows are written in their own short transaction: a usage write failure must
never break the reply path, so the recorder reports the failure through the
structured logger and moves on.
"""

from decimal import Decimal

import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from src.domain.ports import CompletionResult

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
}
"""Prompt id to llm_call_type mapping (the in and out distinction for the
guardrail classifier is resolved at its call site in t-v1-guardrails)."""


class UsageRepository:
    """The usage recorder implementation for the LLM client."""

    def __init__(self, engine: AsyncEngine) -> None:
        """Bind the recorder to the process engine."""
        self._engine = engine
        self._logger = structlog.get_logger()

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
                        "call_type": CALL_TYPE_BY_PROMPT_ID.get(
                            result.prompt_id, "composer"
                        ),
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
                "llm_usage.record_failed", error=str(error), prompt_id=result.prompt_id
            )
