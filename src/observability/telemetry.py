"""Per message telemetry context (FR-23, FR-25, OBS-1).

One telemetry object is bound to the current request task for the duration
of one webhook delivery: per stage latency, provider call details, fallback
and cache flags, prompt versions and accumulated cost. Context variables
keep concurrent deliveries isolated on the shared process resources, the
same pattern as the per request LLM token budget.
"""

import time
from collections.abc import Generator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from decimal import Decimal

from src.domain.ports import LlmUsageRecord


def _new_stage_durations() -> dict[str, int]:
    """Create an empty typed stage duration map."""
    return {}


def _new_usage_records() -> list[LlmUsageRecord]:
    """Create an empty typed usage record buffer."""
    return []


def _new_prompt_versions() -> dict[str, str]:
    """Create an empty typed prompt version map."""
    return {}


def _new_actions() -> list[dict[str, object]]:
    """Create an empty typed action list."""
    return []


_current_telemetry: ContextVar["MessageTelemetry | None"] = ContextVar(
    "message_telemetry", default=None
)


@dataclass
class MessageTelemetry:
    """Mutable per message collector flushed in the decision transaction."""

    primary_provider: str
    started_ns: int = field(default_factory=time.perf_counter_ns)
    stage_durations_ms: dict[str, int] = field(default_factory=_new_stage_durations)
    usage_records: list[LlmUsageRecord] = field(default_factory=_new_usage_records)
    prompt_versions: dict[str, str] = field(default_factory=_new_prompt_versions)
    actions: list[dict[str, object]] = field(default_factory=_new_actions)
    cache_hit: bool = False

    def record_stage(self, name: str, duration_ms: int) -> None:
        """Add one stage duration to the message breakdown."""
        self.stage_durations_ms[name] = (
            self.stage_durations_ms.get(name, 0) + duration_ms
        )

    def record_usage(self, record: LlmUsageRecord) -> None:
        """Collect one provider call's usage and prompt version."""
        self.usage_records.append(record)
        self.prompt_versions[record.prompt_id] = record.prompt_version

    def mark_last_outcome(self, outcome: str) -> None:
        """Update the latest call outcome after schema validation failure."""
        if not self.usage_records:
            return
        last = self.usage_records[-1]
        self.usage_records[-1] = last.model_copy(update={"outcome": outcome})

    @property
    def provider_calls(self) -> int:
        """How many provider calls this message attempted."""
        return len(self.usage_records)

    @property
    def retries(self) -> int:
        """Total bounded provider retry attempts reported by the adapters."""
        return sum(record.retry_count for record in self.usage_records)

    @property
    def fallback_used(self) -> bool:
        """Whether any provider call used a non primary provider."""
        return any(
            record.provider != self.primary_provider for record in self.usage_records
        )

    @property
    def cost_usd(self) -> Decimal:
        """Total Decimal cost of every model call for this message."""
        return sum((record.cost_usd for record in self.usage_records), Decimal("0"))

    def elapsed_ms(self) -> int:
        """Total elapsed wall clock milliseconds for this message."""
        return int((time.perf_counter_ns() - self.started_ns) / 1_000_000)


@contextmanager
def telemetry_session(
    primary_provider: str,
) -> Generator[MessageTelemetry]:
    """Bind a fresh message telemetry collector to the current task."""
    telemetry = MessageTelemetry(primary_provider=primary_provider)
    token = _current_telemetry.set(telemetry)
    try:
        yield telemetry
    finally:
        _current_telemetry.reset(token)


def get_current_telemetry() -> MessageTelemetry | None:
    """Return the current task's message telemetry, if any."""
    return _current_telemetry.get()


@contextmanager
def observe_stage(name: str) -> Generator[None]:
    """Time one named pipeline stage into the current telemetry."""
    started_ns = time.perf_counter_ns()
    try:
        yield
    finally:
        telemetry = get_current_telemetry()
        if telemetry is not None:
            elapsed_ms = int((time.perf_counter_ns() - started_ns) / 1_000_000)
            telemetry.record_stage(name, elapsed_ms)
