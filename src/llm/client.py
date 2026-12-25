"""The LLM client: fallback chain, structured output, budget, usage recording.

The chain runs the primary adapter then the fallback adapter, then raises
AllProvidersDownError for the caller's template fallback (FR-18, EC-F-02).
Structured output validates the JSON against the schema and repairs once
before failing closed (EC-F-04). Every call's token count feeds the per
message budget guard (FR-25), and every call records an llm_usage row with
Decimal cost from the pricing table (ED-07, ED-23).
"""

import time
from contextvars import ContextVar
from decimal import Decimal
from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict, ValidationError

from src.config import Settings
from src.config.enums import LlmProvider
from src.config.pricing import cost_usd, find_pricing, round_usd_cost
from src.domain.failure_seam import FailureSeam, current_failure_seam
from src.domain.ports import (
    AllProvidersDownError,
    ChatMessage,
    CompletionPort,
    CompletionResult,
    InvalidOutputError,
    LlmUsageRecord,
    OutputModelT,
    ProviderError,
    ProviderTimeoutError,
    TokenBudgetExceededError,
)
from src.llm.prompts import LoadedPrompt, load_prompt
from src.observability.telemetry import get_current_telemetry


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


class BudgetState(BaseModel):
    """The running token count for one message pipeline (FR-25)."""

    model_config = ConfigDict(extra="forbid")

    tokens_used: int = 0

    def would_breach(self, settings: Settings, incoming_tokens: int) -> bool:
        """Whether admitting incoming tokens would breach the budget."""
        return self.tokens_used + incoming_tokens > settings.token_budget_per_message


class LlmClient:
    """The completion chain the agents call (primary, fallback, templates).

    The per message budget lives in a ContextVar rather than an instance
    attribute: the app shares one client across concurrent requests, and each
    request task must own an independent token budget (FR-25).
    """

    def __init__(
        self,
        primary: CompletionPort,
        fallback: CompletionPort,
        settings: Settings,
        usage_recorder: UsageRecorder | None = None,
    ) -> None:
        """Wire the chain: primary, fallback and the usage recorder."""
        self._primary = primary
        self._fallback = fallback
        self._settings = settings
        self._usage_recorder = usage_recorder
        self._budget: ContextVar[BudgetState | None] = ContextVar(
            f"llm_budget_{id(self)}", default=None
        )

    @property
    def primary_provider(self) -> str:
        """The configured primary provider identifier."""
        return self._primary.provider

    def reset_budget(self) -> None:
        """Reset this task's per message budget at pipeline start (FR-25)."""
        self._budget.set(BudgetState())

    def _current_budget(self) -> BudgetState:
        """Return this task's budget, creating it on first direct use."""
        budget = self._budget.get()
        if budget is None:
            budget = BudgetState()
            self._budget.set(budget)
        return budget

    async def complete_structured(
        self,
        prompt_id: str,
        prompt_version: str,
        messages: tuple[ChatMessage, ...],
        output_model: type[OutputModelT],
        max_output_tokens: int = 500,
        timeout_s: float | None = None,
        instruction_suffix: str = "",
    ) -> tuple[OutputModelT, CompletionResult]:
        """Complete with a strict schema: primary, fallback, one repair, fail closed.

        The repair attempt sends the invalid output back with the schema
        error once (EC-F-04); a second failure raises InvalidOutputError and
        the caller degrades to templates.
        """
        prompt = load_prompt(prompt_id, prompt_version)
        timeout = self._resolve_timeout(timeout_s)
        schema = output_model.model_json_schema()
        prompt_messages = self._prepend_prompt(prompt, messages, instruction_suffix)
        result = await self._complete_with_chain(
            prompt, prompt_messages, max_output_tokens, timeout, schema
        )
        parsed = self._parse_output(result.text, output_model)
        if parsed is not None:
            return parsed, result
        self._mark_invalid_output()
        repair_messages = (
            *prompt_messages,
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
            prompt, repair_messages, max_output_tokens, timeout, schema
        )
        repaired = self._parse_output(repair_result.text, output_model)
        if repaired is not None:
            return repaired, repair_result
        self._mark_invalid_output()
        raise InvalidOutputError(
            f"structured output for {prompt.prompt_id} failed schema validation after one repair"
        )

    async def complete_text(
        self,
        prompt_id: str,
        prompt_version: str,
        messages: tuple[ChatMessage, ...],
        max_output_tokens: int = 500,
        timeout_s: float | None = None,
        instruction_suffix: str = "",
    ) -> tuple[str, CompletionResult]:
        """Complete a plain text prompt through the same chain."""
        prompt = load_prompt(prompt_id, prompt_version)
        timeout = self._resolve_timeout(timeout_s)
        prompt_messages = self._prepend_prompt(prompt, messages, instruction_suffix)
        result = await self._complete_with_chain(
            prompt, prompt_messages, max_output_tokens, timeout, None
        )
        return result.text, result

    def _prepend_prompt(
        self,
        prompt: LoadedPrompt,
        messages: tuple[ChatMessage, ...],
        instruction_suffix: str,
    ) -> tuple[ChatMessage, ...]:
        """Bind the versioned prompt content as the leading system message."""
        system_content = prompt.content
        if instruction_suffix:
            system_content = f"{system_content}\n\n{instruction_suffix}"
        return (
            ChatMessage(role="system", content=system_content),
            *messages,
        )

    def _resolve_timeout(self, timeout_s: float | None) -> float:
        """Use the caller's derived timeout or the configured deep timeout."""
        if timeout_s is None:
            return self._settings.deep_llm_timeout_s
        return timeout_s

    def _mark_invalid_output(self) -> None:
        """Record that the latest provider call failed schema validation."""
        telemetry = get_current_telemetry()
        if telemetry is not None:
            telemetry.mark_last_outcome("invalid_output")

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
    ) -> CompletionResult:
        """Run primary then fallback, then fail typed (FR-18)."""
        seam = current_failure_seam()
        if seam is FailureSeam.LLM_ALL_DOWN:
            raise AllProvidersDownError(
                f"failure seam {seam.value} active for {prompt.prompt_id}"
            )
        if seam is not FailureSeam.LLM_PRIMARY_DOWN:
            try:
                return await self._complete_on(
                    self._primary,
                    prompt,
                    messages,
                    max_output_tokens,
                    timeout_s,
                    output_schema,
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
    ) -> CompletionResult:
        """Run one adapter with the budget guard and the usage recording."""
        budget = self._current_budget()
        if budget.would_breach(self._settings, max_output_tokens):
            raise TokenBudgetExceededError(
                "pipeline token budget breached, degrade to templates (FR-25)"
            )
        started_ns = time.perf_counter_ns()
        try:
            result = await adapter.complete(
                messages,
                prompt.prompt_id,
                max_output_tokens=max_output_tokens,
                timeout_s=timeout_s,
                output_schema=output_schema,
            )
        except ProviderTimeoutError as error:
            self._record_failure(
                adapter, prompt, started_ns, "timeout", error.retry_count
            )
            raise
        except ProviderError as error:
            self._record_failure(
                adapter, prompt, started_ns, "failed", error.retry_count
            )
            raise
        budget.tokens_used += result.prompt_tokens + result.completion_tokens
        try:
            await self._record(result, prompt.version)
        except ProviderError:
            self._record_failure(
                adapter, prompt, started_ns, "failed", result.retry_count
            )
            raise
        if budget.tokens_used > self._settings.token_budget_per_message:
            raise TokenBudgetExceededError(
                "pipeline token budget breached, degrade to templates (FR-25)"
            )
        return result

    def _record_failure(
        self,
        adapter: CompletionPort,
        prompt: LoadedPrompt,
        started_ns: int,
        outcome: Literal["timeout", "failed"],
        retry_count: int,
    ) -> None:
        """Buffer a failed provider call for the KPI and usage accounting."""
        telemetry = get_current_telemetry()
        if telemetry is None:
            return
        telemetry.record_usage(
            LlmUsageRecord(
                prompt_id=prompt.prompt_id,
                prompt_version=prompt.version,
                provider=adapter.provider,
                model=adapter.model,
                prompt_tokens=0,
                completion_tokens=0,
                cached_tokens=0,
                cost_usd=Decimal("0"),
                latency_ms=int((time.perf_counter_ns() - started_ns) / 1_000_000),
                ttft_ms=None,
                retry_count=retry_count,
                outcome=outcome,
            )
        )

    async def _record(self, result: CompletionResult, prompt_version: str) -> None:
        """Record the usage row with Decimal cost (ED-23)."""
        provider = LlmProvider(result.provider)
        pricing = find_pricing(provider, result.model)
        if pricing is None:
            raise ProviderError(
                f"no pricing row for {result.provider}/{result.model}: costs cannot be recorded"
            )
        try:
            cost = cost_usd(
                pricing,
                result.prompt_tokens,
                result.cached_tokens,
                result.completion_tokens,
            )
        except ValueError as error:
            raise ProviderError(
                f"invalid cached token accounting for "
                f"{result.provider}/{result.model}: {error}",
                retry_count=result.retry_count,
            ) from error
        rounded_cost = round_usd_cost(cost)
        telemetry = get_current_telemetry()
        if telemetry is not None:
            telemetry.record_usage(
                LlmUsageRecord(
                    prompt_id=result.prompt_id,
                    prompt_version=prompt_version,
                    provider=result.provider,
                    model=result.model,
                    prompt_tokens=result.prompt_tokens,
                    completion_tokens=result.completion_tokens,
                    cached_tokens=result.cached_tokens,
                    cost_usd=rounded_cost,
                    latency_ms=result.latency_ms,
                    ttft_ms=result.ttft_ms,
                    retry_count=result.retry_count,
                    outcome="succeeded",
                )
            )
            return
        if self._usage_recorder is None:
            return
        await self._usage_recorder.record_usage(
            result, prompt_version, rounded_cost, "succeeded"
        )
