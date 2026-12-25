"""Unit tests for the reply latency budget wrapper (FR-18, AC-18.3)."""

import asyncio
import time

import pytest
from pydantic import BaseModel
from structlog.testing import capture_logs

from src.agents.budget import ReplyBudgetLlmClient
from src.domain.ports import (
    AllProvidersDownError,
    ChatMessage,
    CompletionResult,
    OutputModelT,
)


class _SampleOutput(BaseModel):
    value: str


def _completion(text: str = "hello") -> CompletionResult:
    return CompletionResult(
        text=text,
        prompt_tokens=1,
        completion_tokens=1,
        cached_tokens=0,
        provider="fake",
        model="fake",
        prompt_id="sample",
        latency_ms=1,
    )


class _SlowLlm:
    """Fake LLM port with scripted latency and call observation."""

    def __init__(self, delay_s: float = 0.0) -> None:
        self.delay_s = delay_s
        self.structured_timeouts: list[float] = []
        self.text_timeouts: list[float] = []
        self.structured_calls = 0
        self.text_calls = 0
        self.reset_calls = 0

    def reset_budget(self) -> None:
        self.reset_calls += 1

    async def complete_structured(
        self,
        prompt_id: str,
        prompt_version: str,
        messages: tuple[ChatMessage, ...],
        output_model: type[OutputModelT],
        max_output_tokens: int = 500,
        timeout_s: float = 12.0,
        instruction_suffix: str = "",
    ) -> tuple[OutputModelT, CompletionResult]:
        _ = prompt_version, messages, max_output_tokens, instruction_suffix
        self.structured_calls += 1
        self.structured_timeouts.append(timeout_s)
        await asyncio.sleep(self.delay_s)
        parsed = output_model.model_validate({"value": prompt_id})
        return parsed, _completion()

    async def complete_text(
        self,
        prompt_id: str,
        prompt_version: str,
        messages: tuple[ChatMessage, ...],
        max_output_tokens: int = 500,
        timeout_s: float = 12.0,
        instruction_suffix: str = "",
    ) -> tuple[str, CompletionResult]:
        _ = prompt_version, messages, max_output_tokens, instruction_suffix
        self.text_calls += 1
        self.text_timeouts.append(timeout_s)
        await asyncio.sleep(self.delay_s)
        return prompt_id, _completion()


async def test_structured_call_is_capped_to_remaining_budget() -> None:
    inner = _SlowLlm(delay_s=0.01)
    client = ReplyBudgetLlmClient(inner, 2.0)
    output, _ = await client.complete_structured(
        "intent-extractor",
        "v1",
        (ChatMessage(role="user", content="hi"),),
        _SampleOutput,
        timeout_s=12.0,
    )
    assert output.value == "intent-extractor"
    assert 0 < inner.structured_timeouts[0] <= 2.0


async def test_structured_slow_call_discards_and_logs_budget_exceeded() -> None:
    inner = _SlowLlm(delay_s=1.0)
    client = ReplyBudgetLlmClient(inner, 0.05)
    started = time.monotonic()
    with capture_logs() as logs, pytest.raises(AllProvidersDownError):
        await client.complete_structured(
            "intent-extractor",
            "v1",
            (ChatMessage(role="user", content="hi"),),
            _SampleOutput,
        )
    elapsed = time.monotonic() - started
    assert elapsed < 0.5
    assert any(
        entry.get("event") == "reply.budget_exceeded"
        and entry.get("prompt_id") == "intent-extractor"
        for entry in logs
    )


async def test_text_slow_call_discards_and_logs_budget_exceeded() -> None:
    inner = _SlowLlm(delay_s=1.0)
    client = ReplyBudgetLlmClient(inner, 0.05)
    with capture_logs() as logs, pytest.raises(AllProvidersDownError):
        await client.complete_text(
            "reply-composer",
            "v1",
            (ChatMessage(role="user", content="hi"),),
        )
    assert any(
        entry.get("event") == "reply.budget_exceeded"
        and entry.get("prompt_id") == "reply-composer"
        for entry in logs
    )


async def test_exhausted_budget_fails_fast_without_second_inner_call() -> None:
    inner = _SlowLlm(delay_s=0.2)
    client = ReplyBudgetLlmClient(inner, 0.05)
    with pytest.raises(AllProvidersDownError):
        await client.complete_text(
            "first", "v1", (ChatMessage(role="user", content="hi"),)
        )
    assert inner.text_calls == 1
    started = time.monotonic()
    with pytest.raises(AllProvidersDownError):
        await client.complete_text(
            "second", "v1", (ChatMessage(role="user", content="hi"),)
        )
    assert time.monotonic() - started < 0.05
    assert inner.text_calls == 1
    client.reset_budget()
    assert inner.reset_calls == 1
