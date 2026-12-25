"""Refund execution state machine against the payment provider (FR-12, R1, R2).

Every attempt carries the immutable idempotency key created with the request
row. Timeouts are unknown outcomes: the executor reconciles with the same
key or the provider ledger before any success state, never blindly retries
with a new key. Retryable 429/500 responses back off up to two retries then
fail closed. Permanent 409/400 responses and ledger mismatches are held for
staff, audited and alerted, never retried.
"""

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Protocol

from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from src.config import Settings
from src.infrastructure.action_repository import (
    ActionRepository,
    ActionRequestRecord,
)
from src.infrastructure.audit_repository import AuditRepository
from src.infrastructure.payments_adapter import (
    LedgerRefund,
    PaymentCallResult,
    PaymentProviderError,
)
from src.observability import get_logger

logger = get_logger(__name__)

MAX_REFUND_ATTEMPTS: int = 3
"""First attempt plus the two bounded retries allowed by SPEC 12.2."""

RETRY_BACKOFF_BASE_SECONDS: float = 0.5
"""Exponential backoff base between retryable attempts (U-05)."""

UNKNOWN_RETRY_BACKOFF_SECONDS: int = 15
"""Delay before the recovery sweep retries an unresolved unknown outcome."""


class PaymentGateway(Protocol):
    """The provider port the refund executor depends on."""

    async def refund(
        self,
        *,
        tenant: str,
        order_id: str,
        amount_bdt: int,
        idempotency_key: str,
    ) -> PaymentCallResult:
        """Call the provider refund endpoint once."""
        ...

    async def lookup_refunds(self, *, tenant: str, order_id: str) -> list[LedgerRefund]:
        """Read the provider ledger for reconciliation."""
        ...


async def _get_request(
    engine: AsyncEngine, action_request_id: str
) -> ActionRequestRecord | None:
    """Read the current action request row in a short transaction."""
    async with engine.begin() as connection:
        return await ActionRepository(connection).get_action_request(action_request_id)


async def process_refund_action(
    engine: AsyncEngine,
    settings: Settings,
    gateway: PaymentGateway,
    action_request_id: str,
    *,
    worker_id: str = "refund-worker",
) -> str:
    """Advance one approved/pending refund request toward a terminal state."""
    _ = settings
    request = await _get_request(engine, action_request_id)
    if request is None:
        logger.warning("refund.request_missing", action_request_id=action_request_id)
        return "missing"
    while True:
        if request.status not in {"provider_pending", "provider_unknown"}:
            return request.status
        if request.status == "provider_unknown":
            try:
                refunds = await gateway.lookup_refunds(
                    tenant=request.tenant_code, order_id=request.order_id
                )
            except PaymentProviderError as error:
                logger.warning(
                    "refund.ledger_unavailable",
                    action_request_id=request.id,
                    error_type=type(error).__name__,
                )
                return await _schedule_unknown_retry(engine, request, worker_id)
            matching = [
                refund
                for refund in refunds
                if refund.tenant == request.tenant_code
                and refund.order_id == request.order_id
            ]
            if len(matching) == 1 and matching[0].amount_bdt == request.amount_bdt:
                await _reconcile_success(engine, request, matching[0], worker_id)
                return "succeeded"
            if matching:
                await _finalize_ledger_mismatch(
                    engine,
                    request,
                    matching,
                    attempt=request.attempts + 1,
                    worker_id=worker_id,
                )
                return "failed"
        if request.attempts >= MAX_REFUND_ATTEMPTS:
            if request.status == "provider_unknown":
                return await _schedule_unknown_retry(engine, request, worker_id)
            await _finalize_retries_exhausted(engine, request, worker_id)
            return "failed"
        was_unknown = request.status == "provider_unknown"
        attempt_no = request.attempts + 1
        result = await gateway.refund(
            tenant=request.tenant_code,
            order_id=request.order_id,
            amount_bdt=request.amount_bdt,
            idempotency_key=request.idempotency_key,
        )
        if result.outcome == "success":
            await _finalize_success(engine, request, attempt_no, result, worker_id)
            return "succeeded"
        if result.outcome == "unknown_timeout":
            await _mark_unknown(engine, request, attempt_no, result, worker_id)
            next_request = await _get_request(engine, action_request_id)
            if next_request is None:
                return "missing"
            request = next_request
            continue
        if result.outcome == "permanent_rejected":
            await _finalize_permanent(engine, request, attempt_no, result, worker_id)
            return "failed"
        if result.outcome == "ledger_mismatch":
            await _finalize_direct_mismatch(
                engine, request, attempt_no, result, worker_id
            )
            return "failed"
        await _mark_retryable(
            engine, request, attempt_no, result, was_unknown, worker_id
        )
        if attempt_no >= MAX_REFUND_ATTEMPTS:
            if was_unknown:
                return await _schedule_unknown_retry(engine, request, worker_id)
            await _finalize_retries_exhausted_at(
                engine, action_request_id, attempt_no, worker_id
            )
            return "failed"
        await asyncio.sleep(RETRY_BACKOFF_BASE_SECONDS * (2 ** (attempt_no - 1)))
        next_request = await _get_request(engine, action_request_id)
        if next_request is None:
            return "missing"
        request = next_request


async def _audit_transition(
    connection: AsyncConnection,
    request: ActionRequestRecord,
    *,
    new_status: str,
    actor_id: str,
    extra: dict[str, object] | None = None,
) -> None:
    """Write one refund transition audit row (FR-19)."""
    payload: dict[str, object] = {
        "from": request.status,
        "to": new_status,
        "attempts": request.attempts,
    }
    if extra:
        payload.update(extra)
    await AuditRepository(connection).record(
        actor_type="system",
        actor_id=actor_id,
        action="refund_transition",
        tenant_code=request.tenant_code,
        action_request_id=request.id,
        payload=payload,
    )


async def _finalize_success(
    engine: AsyncEngine,
    request: ActionRequestRecord,
    attempt_no: int,
    result: PaymentCallResult,
    worker_id: str,
) -> None:
    """Persist success with the provider refund id on the final state."""
    async with engine.begin() as connection:
        repository = ActionRepository(connection)
        locked = await repository.get_action_request_for_update(request.id)
        if locked is None or locked.status in {"succeeded"}:
            return
        await repository.insert_provider_call(
            action_request_id=locked.id,
            attempt=attempt_no,
            idempotency_key=locked.idempotency_key,
            outcome="success",
            http_status=result.http_status,
            refund_id=result.refund_id,
            latency_ms=result.latency_ms,
        )
        await repository.update_provider_state(
            locked.id,
            status="succeeded",
            attempts=attempt_no,
            next_retry_at=None,
        )
        await _audit_transition(
            connection,
            locked,
            new_status="succeeded",
            actor_id=worker_id,
            extra={
                "attempt": attempt_no,
                "refund_id": result.refund_id,
                "http_status": result.http_status,
                "idempotency_key": locked.idempotency_key,
            },
        )


async def _reconcile_success(
    engine: AsyncEngine,
    request: ActionRequestRecord,
    ledger_refund: LedgerRefund,
    worker_id: str,
) -> None:
    """Persist ledger reconciliation success without a new provider call."""
    async with engine.begin() as connection:
        repository = ActionRepository(connection)
        locked = await repository.get_action_request_for_update(request.id)
        if locked is None or locked.status == "succeeded":
            return
        reconciliation_attempt = locked.attempts + 1
        await repository.insert_provider_call(
            action_request_id=locked.id,
            attempt=reconciliation_attempt,
            idempotency_key=locked.idempotency_key,
            outcome="success",
            http_status=200,
            refund_id=ledger_refund.refund_id,
            latency_ms=0,
        )
        await repository.update_provider_state(
            locked.id,
            status="succeeded",
            attempts=reconciliation_attempt,
            next_retry_at=None,
        )
        await _audit_transition(
            connection,
            locked,
            new_status="succeeded",
            actor_id=worker_id,
            extra={
                "reconciled_from_ledger": True,
                "attempt": reconciliation_attempt,
                "refund_id": ledger_refund.refund_id,
                "idempotency_key": locked.idempotency_key,
            },
        )


async def _mark_unknown(
    engine: AsyncEngine,
    request: ActionRequestRecord,
    attempt_no: int,
    result: PaymentCallResult,
    worker_id: str,
) -> None:
    """Mark a timeout as an unknown outcome requiring reconciliation."""
    async with engine.begin() as connection:
        repository = ActionRepository(connection)
        locked = await repository.get_action_request_for_update(request.id)
        if locked is None or locked.status not in {
            "provider_pending",
            "provider_unknown",
        }:
            return
        await repository.insert_provider_call(
            action_request_id=locked.id,
            attempt=attempt_no,
            idempotency_key=locked.idempotency_key,
            outcome="unknown_timeout",
            http_status=result.http_status,
            refund_id=result.refund_id,
            latency_ms=result.latency_ms,
        )
        await repository.update_provider_state(
            locked.id,
            status="provider_unknown",
            attempts=attempt_no,
            next_retry_at=None,
        )
        if locked.status != "provider_unknown":
            await _audit_transition(
                connection,
                locked,
                new_status="provider_unknown",
                actor_id=worker_id,
                extra={
                    "attempt": attempt_no,
                    "idempotency_key": locked.idempotency_key,
                },
            )
        else:
            await AuditRepository(connection).record(
                actor_type="system",
                actor_id=worker_id,
                action="refund_provider_call",
                tenant_code=locked.tenant_code,
                action_request_id=locked.id,
                payload={
                    "attempt": attempt_no,
                    "outcome": "unknown_timeout",
                    "idempotency_key": locked.idempotency_key,
                },
            )


async def _mark_retryable(
    engine: AsyncEngine,
    request: ActionRequestRecord,
    attempt_no: int,
    result: PaymentCallResult,
    was_unknown: bool,
    worker_id: str,
) -> None:
    """Record a retryable provider response and its backoff timestamp."""
    next_status = "provider_unknown" if was_unknown else "provider_pending"
    next_retry_at = datetime.now(UTC) + timedelta(
        seconds=RETRY_BACKOFF_BASE_SECONDS * (2 ** (attempt_no - 1))
    )
    async with engine.begin() as connection:
        repository = ActionRepository(connection)
        locked = await repository.get_action_request_for_update(request.id)
        if locked is None or locked.status not in {
            "provider_pending",
            "provider_unknown",
        }:
            return
        await repository.insert_provider_call(
            action_request_id=locked.id,
            attempt=attempt_no,
            idempotency_key=locked.idempotency_key,
            outcome="retryable_error",
            http_status=result.http_status,
            refund_id=result.refund_id,
            latency_ms=result.latency_ms,
        )
        await repository.update_provider_state(
            locked.id,
            status=next_status,
            attempts=attempt_no,
            next_retry_at=next_retry_at,
        )
        await AuditRepository(connection).record(
            actor_type="system",
            actor_id=worker_id,
            action="refund_retry_scheduled",
            tenant_code=locked.tenant_code,
            action_request_id=locked.id,
            payload={
                "attempt": attempt_no,
                "http_status": result.http_status,
                "outcome": "retryable_error",
                "next_retry_at": next_retry_at.isoformat(),
                "idempotency_key": locked.idempotency_key,
            },
        )


async def _finalize_retries_exhausted(
    engine: AsyncEngine,
    request: ActionRequestRecord,
    worker_id: str,
) -> None:
    """Transition a retry-exhausted pending request to failed."""
    await _finalize_failed_by_id(engine, request.id, request.attempts, worker_id)


async def _finalize_retries_exhausted_at(
    engine: AsyncEngine,
    action_request_id: str,
    attempt_no: int,
    worker_id: str,
) -> None:
    """Transition a retry-exhausted request to failed after a recorded attempt."""
    await _finalize_failed_by_id(engine, action_request_id, attempt_no, worker_id)


async def _finalize_failed_by_id(
    engine: AsyncEngine,
    action_request_id: str,
    attempt_no: int,
    worker_id: str,
) -> None:
    """Persist terminal failure after retryable attempts were exhausted."""
    async with engine.begin() as connection:
        repository = ActionRepository(connection)
        locked = await repository.get_action_request_for_update(action_request_id)
        if locked is None or locked.status not in {
            "provider_pending",
            "provider_unknown",
        }:
            return
        await repository.update_provider_state(
            locked.id,
            status="failed",
            attempts=attempt_no,
            next_retry_at=None,
        )
        await _audit_transition(
            connection,
            locked,
            new_status="failed",
            actor_id=worker_id,
            extra={
                "reason": "retries_exhausted",
                "attempt": attempt_no,
                "idempotency_key": locked.idempotency_key,
            },
        )


async def _finalize_permanent(
    engine: AsyncEngine,
    request: ActionRequestRecord,
    attempt_no: int,
    result: PaymentCallResult,
    worker_id: str,
) -> None:
    """Hold a permanent provider defect for staff, never retrying (EC-Y-21)."""
    async with engine.begin() as connection:
        repository = ActionRepository(connection)
        locked = await repository.get_action_request_for_update(request.id)
        if locked is None or locked.status not in {
            "provider_pending",
            "provider_unknown",
        }:
            return
        await repository.insert_provider_call(
            action_request_id=locked.id,
            attempt=attempt_no,
            idempotency_key=locked.idempotency_key,
            outcome="permanent_rejected",
            http_status=result.http_status,
            refund_id=result.refund_id,
            latency_ms=result.latency_ms,
        )
        await repository.update_provider_state(
            locked.id,
            status="failed",
            attempts=attempt_no,
            next_retry_at=None,
        )
        await _audit_transition(
            connection,
            locked,
            new_status="failed",
            actor_id=worker_id,
            extra={
                "reason": "permanent_provider_rejection_held_for_staff",
                "http_status": result.http_status,
                "attempt": attempt_no,
                "idempotency_key": locked.idempotency_key,
            },
        )
        await AuditRepository(connection).record(
            actor_type="system",
            actor_id=worker_id,
            action="refund_held_for_staff",
            tenant_code=locked.tenant_code,
            action_request_id=locked.id,
            payload={
                "reason": "permanent_rejected",
                "http_status": result.http_status,
                "attempt": attempt_no,
            },
        )
    logger.error(
        "refund.held_for_staff",
        action_request_id=request.id,
        reason="permanent_rejected",
        http_status=result.http_status,
    )


async def _finalize_direct_mismatch(
    engine: AsyncEngine,
    request: ActionRequestRecord,
    attempt_no: int,
    result: PaymentCallResult,
    worker_id: str,
) -> None:
    """Hold a mismatched direct provider response for staff."""
    async with engine.begin() as connection:
        repository = ActionRepository(connection)
        locked = await repository.get_action_request_for_update(request.id)
        if locked is None or locked.status not in {
            "provider_pending",
            "provider_unknown",
        }:
            return
        await repository.insert_provider_call(
            action_request_id=locked.id,
            attempt=attempt_no,
            idempotency_key=locked.idempotency_key,
            outcome="ledger_mismatch",
            http_status=result.http_status,
            refund_id=result.refund_id,
            latency_ms=result.latency_ms,
        )
        await repository.update_provider_state(
            locked.id,
            status="failed",
            attempts=attempt_no,
            next_retry_at=None,
        )
        await _audit_transition(
            connection,
            locked,
            new_status="failed",
            actor_id=worker_id,
            extra={
                "reason": "ledger_mismatch_held_for_staff",
                "refund_id": result.refund_id,
                "attempt": attempt_no,
            },
        )
        await AuditRepository(connection).record(
            actor_type="system",
            actor_id=worker_id,
            action="refund_held_for_staff",
            tenant_code=locked.tenant_code,
            action_request_id=locked.id,
            payload={
                "reason": "ledger_mismatch",
                "refund_id": result.refund_id,
                "attempt": attempt_no,
            },
        )
    logger.error(
        "refund.held_for_staff",
        action_request_id=request.id,
        reason="ledger_mismatch",
    )


async def _finalize_ledger_mismatch(
    engine: AsyncEngine,
    request: ActionRequestRecord,
    matching: list[LedgerRefund],
    *,
    attempt: int,
    worker_id: str,
) -> None:
    """Hold a provider ledger reconciliation conflict for staff (EC-Y-22)."""
    first = matching[0]
    async with engine.begin() as connection:
        repository = ActionRepository(connection)
        locked = await repository.get_action_request_for_update(request.id)
        if locked is None or locked.status not in {
            "provider_pending",
            "provider_unknown",
        }:
            return
        await repository.insert_provider_call(
            action_request_id=locked.id,
            attempt=attempt,
            idempotency_key=locked.idempotency_key,
            outcome="ledger_mismatch",
            http_status=200,
            refund_id=first.refund_id,
            latency_ms=0,
        )
        await repository.update_provider_state(
            locked.id,
            status="failed",
            attempts=attempt,
            next_retry_at=None,
        )
        await _audit_transition(
            connection,
            locked,
            new_status="failed",
            actor_id=worker_id,
            extra={
                "reason": "ledger_mismatch_held_for_staff",
                "ledger_amount_bdt": first.amount_bdt,
                "expected_amount_bdt": locked.amount_bdt,
                "ledger_record_count": len(matching),
                "refund_id": first.refund_id,
            },
        )
        await AuditRepository(connection).record(
            actor_type="system",
            actor_id=worker_id,
            action="refund_held_for_staff",
            tenant_code=locked.tenant_code,
            action_request_id=locked.id,
            payload={
                "reason": "ledger_mismatch",
                "ledger_amount_bdt": first.amount_bdt,
                "expected_amount_bdt": locked.amount_bdt,
                "ledger_record_count": len(matching),
                "refund_id": first.refund_id,
            },
        )
    logger.error(
        "refund.held_for_staff",
        action_request_id=request.id,
        reason="ledger_mismatch",
        ledger_amount_bdt=first.amount_bdt,
        expected_amount_bdt=request.amount_bdt,
    )


async def _schedule_unknown_retry(
    engine: AsyncEngine,
    request: ActionRequestRecord,
    worker_id: str,
) -> str:
    """Retry unknown reconciliation up to the attempt bound, then hold."""
    async with engine.begin() as connection:
        repository = ActionRepository(connection)
        locked = await repository.get_action_request_for_update(request.id)
        if locked is None or locked.status not in {
            "provider_pending",
            "provider_unknown",
        }:
            return "provider_unknown"
        if locked.attempts >= MAX_REFUND_ATTEMPTS:
            final_attempts = locked.attempts
            await repository.update_provider_state(
                locked.id,
                status="failed",
                attempts=final_attempts,
                next_retry_at=None,
            )
            await _audit_transition(
                connection,
                locked,
                new_status="failed",
                actor_id=worker_id,
                extra={
                    "reason": "unknown_reconciliation_exhausted_held_for_staff",
                    "attempt": final_attempts,
                    "idempotency_key": locked.idempotency_key,
                },
            )
            await AuditRepository(connection).record(
                actor_type="system",
                actor_id=worker_id,
                action="refund_held_for_staff",
                tenant_code=locked.tenant_code,
                action_request_id=locked.id,
                payload={
                    "reason": "unknown_reconciliation_exhausted",
                    "attempts": final_attempts,
                    "idempotency_key": locked.idempotency_key,
                },
            )
            logger.error(
                "refund.held_for_staff",
                action_request_id=locked.id,
                reason="unknown_reconciliation_exhausted",
            )
            return "failed"
        next_attempts = locked.attempts + 1
        next_retry_at = datetime.now(UTC) + timedelta(
            seconds=UNKNOWN_RETRY_BACKOFF_SECONDS
        )
        await repository.update_provider_state(
            locked.id,
            status="provider_unknown",
            attempts=next_attempts,
            next_retry_at=next_retry_at,
        )
        await AuditRepository(connection).record(
            actor_type="system",
            actor_id=worker_id,
            action="refund_recovery_scheduled",
            tenant_code=locked.tenant_code,
            action_request_id=locked.id,
            payload={
                "status": "provider_unknown",
                "next_retry_at": next_retry_at.isoformat(),
                "attempts": next_attempts,
            },
        )
        return "provider_unknown"
