"""Reply latency budget wrapper for the agent LLM port (FR-18, AC-18.3).

SPEC Section 4.18 requires that a slow composer cannot hold a reply past
REPLY_LATENCY_BUDGET_S. The wrapper starts one deadline per message and
caps every model call to the remaining budget. When a call exceeds the
budget, the slow result is discarded, one structured warning is logged and
the callers' existing typed fallback paths produce the deterministic reply.
"""

import asyncio
import time

from src.domain.ports import (
    AllProvidersDownError,
    ChatMessage,
    CompletionResult,
    LlmPort,
    OutputModelT,
)
from src.observability import get_logger

logger = get_logger(__name__)

DEFAULT_CALL_TIMEOUT_S: float = 12.0
"""Default per call timeout when the caller does not override it."""


class ReplyBudgetLlmClient:
    """LlmPort decorator enforcing one reply latency deadline per message."""

    def __init__(self, inner: LlmPort, budget_seconds: float) -> None:
        """Wrap the composed LLM client with a per message deadline."""
        self._inner = inner
        self._budget_seconds = budget_seconds
        self._started_at = time.monotonic()

    def reset_budget(self) -> None:
        """Delegate the token budget reset to the wrapped client."""
        self._inner.reset_budget()

    def _remaining_seconds(self) -> float:
        """Return the seconds left in the reply latency budget."""
        return self._budget_seconds - (time.monotonic() - self._started_at)

    def _budget_exceeded(self, prompt_id: str) -> None:
        """Log the discarded slow model call and raise typed fallback."""
        logger.warning(
            "reply.budget_exceeded",
            prompt_id=prompt_id,
            budget_seconds=self._budget_seconds,
        )

    async def complete_structured(
        self,
        prompt_id: str,
        prompt_version: str,
        messages: tuple[ChatMessage, ...],
        output_model: type[OutputModelT],
        max_output_tokens: int = 500,
        timeout_s: float = DEFAULT_CALL_TIMEOUT_S,
        instruction_suffix: str = "",
    ) -> tuple[OutputModelT, CompletionResult]:
        """Run one structured call inside the remaining reply budget."""
        remaining = self._remaining_seconds()
        if remaining <= 0:
            self._budget_exceeded(prompt_id)
            raise AllProvidersDownError("reply latency budget exceeded")
        call_timeout = min(timeout_s, remaining)
        try:
            async with asyncio.timeout(remaining):
                return await self._inner.complete_structured(
                    prompt_id,
                    prompt_version,
                    messages,
                    output_model,
                    max_output_tokens=max_output_tokens,
                    timeout_s=call_timeout,
                    instruction_suffix=instruction_suffix,
                )
        except TimeoutError as error:
            self._budget_exceeded(prompt_id)
            raise AllProvidersDownError("reply latency budget exceeded") from error

    async def complete_text(
        self,
        prompt_id: str,
        prompt_version: str,
        messages: tuple[ChatMessage, ...],
        max_output_tokens: int = 500,
        timeout_s: float = DEFAULT_CALL_TIMEOUT_S,
        instruction_suffix: str = "",
    ) -> tuple[str, CompletionResult]:
        """Run one text call inside the remaining reply budget."""
        remaining = self._remaining_seconds()
        if remaining <= 0:
            self._budget_exceeded(prompt_id)
            raise AllProvidersDownError("reply latency budget exceeded")
        call_timeout = min(timeout_s, remaining)
        try:
            async with asyncio.timeout(remaining):
                return await self._inner.complete_text(
                    prompt_id,
                    prompt_version,
                    messages,
                    max_output_tokens=max_output_tokens,
                    timeout_s=call_timeout,
                    instruction_suffix=instruction_suffix,
                )
        except TimeoutError as error:
            self._budget_exceeded(prompt_id)
            raise AllProvidersDownError("reply latency budget exceeded") from error


__all__ = ["ReplyBudgetLlmClient"]
