"""Configuration selected failure seam for evaluation and chaos (SPEC 16).

The error evaluation cases must force provider failures and model outages
deterministically. The seam is disabled unless FAILURE_SEAM_ENABLED is true
in configuration, and then a request header selects one bounded mode. The
state object keeps stub attempts and a stub ledger per request context so
retry and reconciliation behavior stays deterministic without touching the
real provider or model network.
"""

from collections.abc import Generator
from contextlib import contextmanager
from contextvars import ContextVar, Token
from dataclasses import dataclass, field
from enum import StrEnum
from uuid import uuid4


class FailureSeam(StrEnum):
    """The bounded deterministic failure modes (SPEC Section 16)."""

    PAYMENTS_429 = "payments_429"
    PAYMENTS_500_ONCE = "payments_500_once"
    PAYMENTS_TIMEOUT_ONCE = "payments_timeout_once"
    PAYMENTS_409 = "payments_409"
    PAYMENTS_400 = "payments_400"
    PAYMENTS_LEDGER_MISMATCH = "payments_ledger_mismatch"
    LLM_PRIMARY_DOWN = "llm_primary_down"
    LLM_ALL_DOWN = "llm_all_down"
    VISION_DAMAGED = "vision_damaged"
    VISION_NOT_DAMAGED = "vision_not_damaged"
    VISION_UNCERTAIN = "vision_uncertain"
    VISION_UNAVAILABLE = "vision_unavailable"
    VOICE_BANGLA = "voice_bangla"
    VOICE_UNAVAILABLE = "voice_unavailable"


class PaymentSeamMode(StrEnum):
    """The payment related seam modes."""

    PAYMENTS_429 = "payments_429"
    PAYMENTS_500_ONCE = "payments_500_once"
    PAYMENTS_TIMEOUT_ONCE = "payments_timeout_once"
    PAYMENTS_409 = "payments_409"
    PAYMENTS_400 = "payments_400"
    PAYMENTS_LEDGER_MISMATCH = "payments_ledger_mismatch"


@dataclass(frozen=True)
class SeamLedgerRefund:
    """One stub provider ledger refund record."""

    tenant: str
    order_id: str
    amount_bdt: int
    refund_id: str


@dataclass
class FailureSeamState:
    """Mutable per request seam state (attempts and stub ledger)."""

    mode: FailureSeam
    attempts: dict[str, int] = field(default_factory=dict[str, int])
    ledger: dict[str, SeamLedgerRefund] = field(
        default_factory=dict[str, SeamLedgerRefund]
    )

    def next_attempt(self, idempotency_key: str) -> int:
        """Return and increment the attempt count for one key."""
        attempt = self.attempts.get(idempotency_key, 0) + 1
        self.attempts[idempotency_key] = attempt
        return attempt

    def record_refund(
        self, idempotency_key: str, tenant: str, order_id: str, amount_bdt: int
    ) -> SeamLedgerRefund:
        """Return the existing stub ledger record or create one."""
        existing = self.ledger.get(idempotency_key)
        if existing is not None:
            return existing
        record = SeamLedgerRefund(
            tenant=tenant,
            order_id=order_id,
            amount_bdt=amount_bdt,
            refund_id=uuid4().hex,
        )
        self.ledger[idempotency_key] = record
        return record


_current_seam: ContextVar[FailureSeamState | None] = ContextVar(
    "failure_seam_state", default=None
)


@contextmanager
def failure_seam_session(
    mode: FailureSeam | str | None,
) -> Generator[FailureSeamState | None]:
    """Bind a fresh failure seam state to the current task context."""
    if mode is None or mode == "":
        token: Token[FailureSeamState | None] = _current_seam.set(None)
        try:
            yield None
        finally:
            _current_seam.reset(token)
        return
    parsed = mode if isinstance(mode, FailureSeam) else FailureSeam(mode)
    state = FailureSeamState(mode=parsed)
    token = _current_seam.set(state)
    try:
        yield state
    finally:
        _current_seam.reset(token)


def current_failure_seam() -> FailureSeam | None:
    """Return the active failure seam mode for the current task, if any."""
    state = _current_seam.get()
    return None if state is None else state.mode


def current_failure_seam_state() -> FailureSeamState | None:
    """Return the mutable state for the current task's seam, if any."""
    return _current_seam.get()


def parse_failure_seam(value: str | None) -> FailureSeam | None:
    """Parse one optional header value, rejecting unknown modes."""
    if value is None or not value.strip():
        return None
    try:
        return FailureSeam(value.strip())
    except ValueError as error:
        raise ValueError(f"unknown failure seam mode: {value!r}") from error


def is_vision_seam(mode: FailureSeam | None) -> bool:
    """Whether the active seam selects a deterministic vision result."""
    return mode in {
        FailureSeam.VISION_DAMAGED,
        FailureSeam.VISION_NOT_DAMAGED,
        FailureSeam.VISION_UNCERTAIN,
        FailureSeam.VISION_UNAVAILABLE,
    }


def is_voice_seam(mode: FailureSeam | None) -> bool:
    """Whether the active seam selects a deterministic voice transcript."""
    return mode in {FailureSeam.VOICE_BANGLA, FailureSeam.VOICE_UNAVAILABLE}


def is_payment_seam(mode: FailureSeam | None) -> bool:
    """Whether the active seam affects the payment provider transport."""
    return mode in {
        FailureSeam.PAYMENTS_429,
        FailureSeam.PAYMENTS_500_ONCE,
        FailureSeam.PAYMENTS_TIMEOUT_ONCE,
        FailureSeam.PAYMENTS_409,
        FailureSeam.PAYMENTS_400,
        FailureSeam.PAYMENTS_LEDGER_MISMATCH,
    }
