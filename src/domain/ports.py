"""Typed LLM ports for the agents layer (ED-21, ARCHITECTURE Section 4).

The agents and handlers depend on these interfaces; the concrete adapters
live in src/llm and are wired at composition time. Feature code never
imports a provider SDK or a provider module directly (U-01).
"""

from typing import Literal, Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict, Field

from src.domain.errors import DomainError

DEFAULT_COMPLETION_MAX_TOKENS: int = 500
"""The composer's output cap (SPEC 8); callers override per agent."""


class ChatMessage(BaseModel):
    """One prompt message (system or user, temperature 0 agents)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    role: Literal["system", "user"]
    content: str = Field(min_length=1)


class CompletionResult(BaseModel):
    """One completed call with the usage facts the cost accounting needs."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    text: str
    prompt_tokens: int = Field(ge=0)
    completion_tokens: int = Field(ge=0)
    cached_tokens: int = Field(ge=0)
    provider: str
    model: str
    prompt_id: str
    latency_ms: int = Field(ge=0)
    ttft_ms: int | None = None


class EmbeddingResult(BaseModel):
    """One embedding batch with its usage facts."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    vectors: tuple[tuple[float, ...], ...]
    prompt_tokens: int = Field(ge=0)
    provider: str
    model: str
    latency_ms: int = Field(ge=0)


@runtime_checkable
class CompletionPort(Protocol):
    """The completion capability every adapter implements (ED-21)."""

    async def complete(
        self,
        messages: tuple[ChatMessage, ...],
        prompt_id: str,
        max_output_tokens: int = DEFAULT_COMPLETION_MAX_TOKENS,
        timeout_s: float = 12.0,
        output_schema: dict[str, object] | None = None,
    ) -> CompletionResult:
        """Complete one prompt and return the typed result."""
        ...


@runtime_checkable
class EmbeddingPort(Protocol):
    """The embedding capability for the semantic cache (ED-32)."""

    async def embed(self, texts: tuple[str, ...]) -> EmbeddingResult:
        """Embed a batch of texts and return the typed result."""
        ...


class LlmError(DomainError):
    """Base class for LLM layer failures (typed, never swallowed)."""


class ProviderTimeoutError(LlmError):
    """A provider call exceeded its timeout (EC-F-01)."""


class ProviderError(LlmError):
    """A provider returned an error after bounded retries (EC-F-02)."""


class AllProvidersDownError(LlmError):
    """The primary and the fallback both failed (EC-F-02)."""


class InvalidOutputError(LlmError):
    """Structured output failed schema validation after one repair (EC-F-04)."""


class TokenBudgetExceededError(LlmError):
    """The pipeline token budget would be breached (FR-25 degradation signal)."""
