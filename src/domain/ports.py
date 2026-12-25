"""Typed LLM ports for the agents layer (ED-21, ARCHITECTURE Section 4).

The agents and handlers depend on these interfaces; the concrete adapters
live in src/llm and are wired at composition time. Feature code never
imports a provider SDK or a provider module directly (U-01).
"""

from decimal import Decimal
from typing import Literal, Protocol, TypeVar, runtime_checkable

from pydantic import BaseModel, ConfigDict, Field

from src.domain.errors import DomainError
from src.domain.media import AsrTranscript, VisionAssessment

DEFAULT_COMPLETION_MAX_TOKENS: int = 500
"""The composer's output cap (SPEC 8); callers override per agent."""

OutputModelT = TypeVar("OutputModelT", bound=BaseModel)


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
    retry_count: int = Field(default=0, ge=0)


class EmbeddingResult(BaseModel):
    """One embedding batch with its usage facts."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    vectors: tuple[tuple[float, ...], ...]
    prompt_tokens: int = Field(ge=0)
    provider: str
    model: str
    latency_ms: int = Field(ge=0)


class LlmUsageRecord(BaseModel):
    """One model call's typed usage facts, buffered before persistence."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    prompt_id: str = Field(min_length=1)
    prompt_version: str = Field(min_length=1)
    provider: str = Field(min_length=1)
    model: str = Field(min_length=1)
    prompt_tokens: int = Field(ge=0)
    completion_tokens: int = Field(ge=0)
    cached_tokens: int = Field(ge=0)
    cost_usd: Decimal = Field(ge=Decimal("0"))
    latency_ms: int = Field(ge=0)
    ttft_ms: int | None = Field(default=None, ge=0)
    retry_count: int = Field(default=0, ge=0)
    outcome: Literal["succeeded", "failed", "timeout", "invalid_output"]


@runtime_checkable
class CompletionPort(Protocol):
    """The completion capability every adapter implements (ED-21)."""

    @property
    def provider(self) -> str:
        """The provider identifier recorded on usage rows."""
        ...

    @property
    def model(self) -> str:
        """The configured model id for this adapter."""
        ...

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
class LlmPort(Protocol):
    """The model-agnostic completion port the agents depend on (U-01).

    Agents receive this interface through composition time and never import
    an adapter or prompt module (ARCHITECTURE Section 4). Prompt loading and
    the primary/fallback chain stay inside the adapter implementation.
    """

    def reset_budget(self) -> None:
        """Reset the per message token budget (FR-25)."""
        ...

    async def complete_structured(
        self,
        prompt_id: str,
        prompt_version: str,
        messages: tuple[ChatMessage, ...],
        output_model: type[OutputModelT],
        max_output_tokens: int = DEFAULT_COMPLETION_MAX_TOKENS,
        timeout_s: float = 12.0,
        instruction_suffix: str = "",
    ) -> tuple[OutputModelT, CompletionResult]:
        """Complete with a strict structured output schema."""
        ...

    async def complete_text(
        self,
        prompt_id: str,
        prompt_version: str,
        messages: tuple[ChatMessage, ...],
        max_output_tokens: int = DEFAULT_COMPLETION_MAX_TOKENS,
        timeout_s: float = 12.0,
        instruction_suffix: str = "",
    ) -> tuple[str, CompletionResult]:
        """Complete a plain text prompt."""
        ...


@runtime_checkable
class EmbeddingPort(Protocol):
    """The embedding capability for the semantic cache (ED-32)."""

    async def embed(self, texts: tuple[str, ...]) -> EmbeddingResult:
        """Embed a batch of texts and return the typed result."""
        ...


@runtime_checkable
class AsrPort(Protocol):
    """The model-agnostic speech transcription port (ED-53)."""

    async def transcribe(
        self,
        *,
        content: bytes,
        media_type: str,
        timeout_s: float,
    ) -> AsrTranscript:
        """Transcribe one audio upload into text."""
        ...


@runtime_checkable
class VisionPort(Protocol):
    """The model-agnostic damage photo assessment port (ED-52)."""

    async def assess(
        self,
        *,
        content: bytes,
        media_type: str,
        timeout_s: float,
    ) -> VisionAssessment:
        """Assess one image upload and return a typed verdict."""
        ...


class LlmError(DomainError):
    """Base class for LLM layer failures (typed, never swallowed)."""


class ProviderTimeoutError(LlmError):
    """A provider call exceeded its timeout (EC-F-01)."""

    def __init__(self, message: str, *, retry_count: int = 0) -> None:
        """Store the safe message and how many retries already happened."""
        super().__init__(message)
        self.retry_count = retry_count


class ProviderError(LlmError):
    """A provider returned an error after bounded retries (EC-F-02)."""

    def __init__(self, message: str, *, retry_count: int = 0) -> None:
        """Store the safe message and how many retries already happened."""
        super().__init__(message)
        self.retry_count = retry_count


class AllProvidersDownError(LlmError):
    """The primary and the fallback both failed (EC-F-02)."""


class InvalidOutputError(LlmError):
    """Structured output failed schema validation after one repair (EC-F-04)."""


class TokenBudgetExceededError(LlmError):
    """The pipeline token budget would be breached (FR-25 degradation signal)."""
