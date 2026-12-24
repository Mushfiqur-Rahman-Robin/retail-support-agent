"""The LLM client: fallback chain, structured output, budget, usage recording.

The chain runs the primary adapter then the fallback adapter, then raises
AllProvidersDownError for the caller's template fallback (FR-18, EC-F-02).
Structured output validates the JSON against the schema and repairs once
before failing closed (EC-F-04). Every call's token count feeds the per
message budget guard (FR-25), and every call records an llm_usage row with
Decimal cost from the pricing table (ED-07, ED-23).
"""

from decimal import Decimal
from typing import Protocol, TypeVar

from pydantic import BaseModel, ConfigDict, ValidationError

from src.config import Settings
from src.config.enums import LlmProvider
from src.config.pricing import cost_usd, find_pricing, round_usd_cost
from src.domain.ports import (
    AllProvidersDownError,
    ChatMessage,
    CompletionPort,
    CompletionResult,
    InvalidOutputError,
    ProviderError,
    ProviderTimeoutError,
    TokenBudgetExceededError,
)
from src.llm.prompts import LoadedPrompt


class UsageRecorder(Protocol):
    """The port the client records usage through (infrastructure owned)."""

    async def record_usage(
        self,
        result: CompletionResult,
        prompt_version: str,
        cost_usd: Decimal,
        outcome: str,
        decision_id: int | None = None,
    ) -> None:
        """Persist one llm_usage row."""
        ...


OutputModelT = TypeVar("OutputModelT", bound=BaseModel)


class BudgetState(BaseModel):
    """The running token count for one message pipeline (FR-25)."""

    model_config = ConfigDict(extra="forbid", frozen=False)

    tokens_used: int = 0

    def would_breach(self, settings: Settings, incoming_tokens: int) -> bool:
        """Whether admitting incoming tokens would breach the budget."""
        return self.tokens_used + incoming_tokens > settings.token_budget_per_message


class LlmClient:
    """The completion chain the agents call (primary, fallback, templates)."""

    def __init__(
        self,
        primary: CompletionPort,
        fallback: CompletionPort,
        settings: Settings,
        usage_recorder: UsageRecorder | None = None,
    ) -> None:
        """Wire the chain: primary, fallback, the budget state and the recorder."""
        self._primary = primary
        self._fallback = fallback
        self._settings = settings
        self._usage_recorder = usage_recorder
        self._budget = BudgetState()

    def reset_budget(self) -> None:
        """Reset the per message budget at pipeline start (FR-25)."""
        self._budget = BudgetState()

    async def complete_structured(
        self,
        prompt: LoadedPrompt,
        messages: tuple[ChatMessage, ...],
        output_model: type[OutputModelT],
        max_output_tokens: int = 500,
        timeout_s: float = 12.0,
        decision_id: int | None = None,
    ) -> tuple[OutputModelT, CompletionResult]:
        """Complete with a strict schema: primary, fallback, one repair, fail closed.

        The repair attempt sends the invalid output back with the schema
        error once (EC-F-04); a second failure raises InvalidOutputError and
        the caller degrades to templates.
        """
        schema = output_model.model_json_schema()
        result = await self._complete_with_chain(
            prompt, messages, max_output_tokens, timeout_s, schema, decision_id
        )
        parsed = self._parse_output(result.text, output_model)
        if parsed is not None:
            return parsed, result
        repair_messages = (
            *messages,
            ChatMessage(role="user", content=result.text),
            ChatMessage(
                role="user",
                content=(
                    "The reply above is not valid JSON for the required schema: "
                    f"{schema}. Reply with JSON only in the exact schema."
                ),
            ),
        )
        repair_result = await self._complete_with_chain(
            prompt, repair_messages, max_output_tokens, timeout_s, schema, decision_id
        )
        repaired = self._parse_output(repair_result.text, output_model)
        if repaired is not None:
            return repaired, repair_result
        raise InvalidOutputError(
            f"structured output for {prompt.prompt_id} failed schema validation after one repair"
        )

    async def complete_text(
        self,
        prompt: LoadedPrompt,
        messages: tuple[ChatMessage, ...],
        max_output_tokens: int = 500,
        timeout_s: float = 12.0,
        decision_id: int | None = None,
    ) -> tuple[str, CompletionResult]:
        """Complete a plain text prompt through the same chain."""
        result = await self._complete_with_chain(
            prompt, messages, max_output_tokens, timeout_s, None, decision_id
        )
        return result.text, result

    def _parse_output(
        self, text: str, output_model: type[OutputModelT]
    ) -> OutputModelT | None:
        """Parse the JSON output strictly, returning None when invalid."""
        try:
            return output_model.model_validate_json(text)
        except ValidationError:
            return None

    async def _complete_with_chain(
        self,
        prompt: LoadedPrompt,
        messages: tuple[ChatMessage, ...],
        max_output_tokens: int,
        timeout_s: float,
        output_schema: dict[str, object] | None,
        decision_id: int | None,
    ) -> CompletionResult:
        """Run primary then fallback, then fail typed (FR-18)."""
        try:
            return await self._complete_on(
                self._primary,
                prompt,
                messages,
                max_output_tokens,
                timeout_s,
                output_schema,
                decision_id,
            )
        except (ProviderError, ProviderTimeoutError):
            pass
        try:
            return await self._complete_on(
                self._fallback,
                prompt,
                messages,
                max_output_tokens,
                timeout_s,
                output_schema,
                decision_id,
            )
        except (ProviderError, ProviderTimeoutError) as error:
            raise AllProvidersDownError(
                f"all providers down for {prompt.prompt_id}: {error.message}"
            ) from error

    async def _complete_on(
        self,
        adapter: CompletionPort,
        prompt: LoadedPrompt,
        messages: tuple[ChatMessage, ...],
        max_output_tokens: int,
        timeout_s: float,
        output_schema: dict[str, object] | None,
        decision_id: int | None,
    ) -> CompletionResult:
        """Run one adapter with the budget guard and the usage recording."""
        if self._budget.would_breach(self._settings, max_output_tokens):
            raise TokenBudgetExceededError(
                "pipeline token budget breached, degrade to templates (FR-25)"
            )
        result = await adapter.complete(
            messages,
            prompt.prompt_id,
            max_output_tokens=max_output_tokens,
            timeout_s=timeout_s,
            output_schema=output_schema,
        )
        self._budget.tokens_used += result.prompt_tokens + result.completion_tokens
        if self._budget.tokens_used > self._settings.token_budget_per_message:
            raise TokenBudgetExceededError(
                "pipeline token budget breached, degrade to templates (FR-25)"
            )
        await self._record(result, prompt.version, decision_id)
        return result

    async def _record(
        self, result: CompletionResult, prompt_version: str, decision_id: int | None
    ) -> None:
        """Record the usage row with Decimal cost (ED-23)."""
        if self._usage_recorder is None:
            return
        provider = LlmProvider(result.provider)
        pricing = find_pricing(provider, result.model)
        if pricing is None:
            raise ProviderError(
                f"no pricing row for {result.provider}/{result.model}: costs cannot be recorded"
            )
        cost = cost_usd(
            pricing,
            result.prompt_tokens,
            result.cached_tokens,
            result.completion_tokens,
        )
        await self._usage_recorder.record_usage(
            result, prompt_version, round_usd_cost(cost), "succeeded", decision_id
        )
