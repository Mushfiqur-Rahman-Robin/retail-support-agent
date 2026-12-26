"""Approvals queue and decision service (STF-1, FR-11, FR-19).

Exactly one concurrent decision wins through a row lock plus the database
unique approval version guard. Every decision records who, when and the note,
and moves the request into the provider pipeline in the same transaction.
Out of scope ids return 404 semantics and the attempt is audited.
"""

from datetime import UTC, datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict
from sqlalchemy.ext.asyncio import AsyncEngine

from src.domain.media import VisionVerdict
from src.infrastructure.action_repository import (
    ActionRepository,
    ActionRequestRecord,
    ApprovalQueueItem,
)
from src.infrastructure.audit_repository import AuditRepository
from src.staff.auth import StaffPrincipal

ALLOWED_STATUS_FILTERS: frozenset[str] = frozenset(
    {
        "pending",
        "pending_approval",
        "approved",
        "rejected",
        "all",
        "requested",
        "awaiting_confirmation",
        "auto_approved",
        "lapsed",
        "provider_pending",
        "provider_unknown",
        "succeeded",
        "failed",
    }
)
"""Status filters accepted by the approvals queue (SPEC Section 7)."""


class StaffServiceError(Exception):
    """Base class for typed staff surface failures."""


class ApprovalNotFoundError(StaffServiceError):
    """The id does not exist inside the staff member's tenant scope."""

    def __init__(self, action_request_id: str) -> None:
        """Store the id for safe error details."""
        super().__init__(action_request_id)
        self.action_request_id = action_request_id


class StaleDecisionError(StaffServiceError):
    """The request is not pending or another decision already won."""

    def __init__(self, current_status: str, reason: str) -> None:
        """Store the current state the loser should see."""
        super().__init__(reason)
        self.current_status = current_status
        self.reason = reason


class PhotoVerificationRequiredError(StaffServiceError):
    """Approval needs the required, verified damage photo (ED-67)."""

    def __init__(self, current_status: str, reason: str) -> None:
        """Store the current state and the required photo reason."""
        super().__init__(reason)
        self.current_status = current_status
        self.reason = reason


def _has_verified_damage_photo(request: ActionRequestRecord) -> bool:
    """Whether a required damage photo exists with a damaged verdict."""
    return (
        request.image_reference is not None
        and request.vision_verdict == VisionVerdict.DAMAGED.value
    )


class ApprovalDecision(BaseModel):
    """The response of one approve or reject action."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str
    status: str
    decision: str
    note: str
    staff_username: str
    order_id: str
    amount_bdt: int
    customer_phone_e164: str
    decided_at: datetime


class RefundRequeueResult(BaseModel):
    """The response of one staff requeue of a failed refund request."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str
    status: str
    attempts: int
    staff_username: str
    order_id: str
    amount_bdt: int
    requeued_at: datetime


def _parse_action_id(raw_id: str) -> str | None:
    """Return the canonical uuid string or None for an invalid id."""
    try:
        return str(UUID(raw_id))
    except (ValueError, AttributeError):
        return None


def _normalize_status_filter(raw_status: str | None) -> str | None:
    """Map the query filter to an action_status value or None for all."""
    if raw_status is None or raw_status == "" or raw_status == "all":
        return None
    if raw_status == "pending":
        return "pending_approval"
    if raw_status not in ALLOWED_STATUS_FILTERS:
        raise ValueError(f"unsupported approval status filter: {raw_status!r}")
    return raw_status


async def list_approval_queue(
    engine: AsyncEngine,
    principal: StaffPrincipal,
    status_filter: str | None = None,
) -> list[ApprovalQueueItem]:
    """List the queue scoped to the principal's tenant, oldest first."""
    normalized = _normalize_status_filter(status_filter)
    async with engine.connect() as connection:
        return await ActionRepository(connection).list_approval_queue(
            tenant_code=principal.tenant_code,
            status=normalized,
        )


async def decide_refund(
    engine: AsyncEngine,
    principal: StaffPrincipal,
    action_request_id: str,
    *,
    decision: str,
    note: str = "",
) -> ApprovalDecision:
    """Approve or reject one pending refund request atomically."""
    if decision not in {"approved", "rejected"}:
        raise ValueError(f"unsupported approval decision: {decision!r}")
    canonical_id = _parse_action_id(action_request_id)
    if canonical_id is None:
        async with engine.begin() as connection:
            await AuditRepository(connection).record(
                actor_type="staff",
                actor_id=principal.username,
                action="approval_attempt_not_found",
                tenant_code=principal.tenant_code,
                payload={"action_request_id": action_request_id[:128]},
            )
        raise ApprovalNotFoundError(action_request_id)

    outcome: ApprovalDecision | None = None
    failure: StaffServiceError | None = None
    async with engine.begin() as connection:
        repository = ActionRepository(connection)
        audit = AuditRepository(connection)
        request = await repository.get_action_request_for_update(
            canonical_id, tenant_code=principal.tenant_code
        )
        if request is None:
            await audit.record(
                actor_type="staff",
                actor_id=principal.username,
                action="approval_attempt_not_found",
                tenant_code=principal.tenant_code,
                payload={"action_request_id": canonical_id},
            )
            failure = ApprovalNotFoundError(canonical_id)
        elif request.status != "pending_approval":
            reason = _invalid_transition_reason(request, decision)
            await audit.record(
                actor_type="staff",
                actor_id=principal.username,
                action="approval_attempt_conflict",
                tenant_code=request.tenant_code,
                action_request_id=request.id,
                payload={
                    "decision": decision,
                    "current_status": request.status,
                    "reason": reason,
                },
            )
            failure = StaleDecisionError(current_status=request.status, reason=reason)
        elif (
            decision == "approved"
            and request.is_photo_required
            and not _has_verified_damage_photo(request)
        ):
            reason = (
                "a damage photo with a damaged vision verdict is required "
                "before this refund can be approved"
            )
            await audit.record(
                actor_type="staff",
                actor_id=principal.username,
                action="approval_attempt_photo_required",
                tenant_code=request.tenant_code,
                action_request_id=request.id,
                payload={
                    "decision": decision,
                    "current_status": request.status,
                    "vision_verdict": request.vision_verdict,
                    "has_image_reference": request.image_reference is not None,
                },
            )
            failure = PhotoVerificationRequiredError(
                current_status=request.status, reason=reason
            )
        else:
            outcome = await _apply_decision(
                connection,
                repository,
                audit,
                principal,
                request,
                decision=decision,
                note=note,
            )
    if failure is not None:
        raise failure
    if outcome is None:
        raise RuntimeError("approval decision produced no outcome")
    return outcome


def _invalid_transition_reason(request: ActionRequestRecord, decision: str) -> str:
    """Explain the invalid transition per EC-Y-16 and EC-Y-17."""
    if decision == "approved":
        return (
            f"request is already {request.status}: an approval can only decide "
            "a pending_approval request"
        )
    if request.status in {
        "approved",
        "provider_pending",
        "provider_unknown",
        "succeeded",
    }:
        return (
            f"request is already {request.status}: an approved or paid refund "
            "cannot be rejected and refund reversal is out of scope"
        )
    return f"request is already {request.status}: no pending approval to reject"


async def _apply_decision(
    connection: object,
    repository: ActionRepository,
    audit: AuditRepository,
    principal: StaffPrincipal,
    request: ActionRequestRecord,
    *,
    decision: str,
    note: str,
) -> ApprovalDecision:
    """Persist the approval row, state transitions and outbox in one tx."""
    _ = connection
    await repository.insert_approval(
        action_request_id=request.id,
        staff_username=principal.username,
        decision=decision,
        note=note,
        request_version=1,
    )
    decided_at = datetime.now(UTC)
    await audit.record(
        actor_type="staff",
        actor_id=principal.username,
        action="approval_decided",
        tenant_code=request.tenant_code,
        action_request_id=request.id,
        payload={
            "decision": decision,
            "note": note,
            "previous_status": request.status,
        },
    )
    if decision == "approved":
        await repository.update_status(request.id, "approved")
        await audit.record(
            actor_type="staff",
            actor_id=principal.username,
            action="refund_transition",
            tenant_code=request.tenant_code,
            action_request_id=request.id,
            payload={"from": "pending_approval", "to": "approved"},
        )
        await repository.update_status(request.id, "provider_pending")
        await audit.record(
            actor_type="rule",
            actor_id="approval_service",
            action="refund_transition",
            tenant_code=request.tenant_code,
            action_request_id=request.id,
            payload={"from": "approved", "to": "provider_pending"},
        )
        await repository.enqueue_outbox(
            "refund_execute", {"action_request_id": request.id}
        )
        final_status = "provider_pending"
    else:
        await repository.update_status(request.id, "rejected")
        await audit.record(
            actor_type="staff",
            actor_id=principal.username,
            action="refund_transition",
            tenant_code=request.tenant_code,
            action_request_id=request.id,
            payload={"from": "pending_approval", "to": "rejected", "note": note},
        )
        final_status = "rejected"
    return ApprovalDecision(
        id=request.id,
        status=final_status,
        decision=decision,
        note=note,
        staff_username=principal.username,
        order_id=request.order_id,
        amount_bdt=request.amount_bdt,
        customer_phone_e164=request.customer_phone_e164,
        decided_at=decided_at,
    )


async def requeue_refund(
    engine: AsyncEngine,
    principal: StaffPrincipal,
    action_request_id: str,
    *,
    note: str = "",
) -> RefundRequeueResult:
    """Staff requeue of a failed refund: new run, same request and key."""
    canonical_id = _parse_action_id(action_request_id)
    if canonical_id is None:
        async with engine.begin() as connection:
            await AuditRepository(connection).record(
                actor_type="staff",
                actor_id=principal.username,
                action="refund_requeue_not_found",
                tenant_code=principal.tenant_code,
                payload={"action_request_id": action_request_id[:128]},
            )
        raise ApprovalNotFoundError(action_request_id)
    outcome: RefundRequeueResult | None = None
    failure: StaffServiceError | None = None
    async with engine.begin() as connection:
        repository = ActionRepository(connection)
        audit = AuditRepository(connection)
        request = await repository.get_action_request_for_update(
            canonical_id, tenant_code=principal.tenant_code
        )
        if request is None:
            await audit.record(
                actor_type="staff",
                actor_id=principal.username,
                action="refund_requeue_not_found",
                tenant_code=principal.tenant_code,
                payload={"action_request_id": canonical_id},
            )
            failure = ApprovalNotFoundError(canonical_id)
        elif request.status != "failed":
            reason = f"request is {request.status}: only failed refunds can be requeued"
            await audit.record(
                actor_type="staff",
                actor_id=principal.username,
                action="refund_requeue_conflict",
                tenant_code=request.tenant_code,
                action_request_id=request.id,
                payload={"current_status": request.status, "reason": reason},
            )
            failure = StaleDecisionError(current_status=request.status, reason=reason)
        else:
            await repository.update_provider_state(
                request.id,
                status="provider_pending",
                attempts=0,
                next_retry_at=None,
            )
            await repository.enqueue_outbox(
                "refund_execute", {"action_request_id": request.id}
            )
            await audit.record(
                actor_type="staff",
                actor_id=principal.username,
                action="refund_requeued",
                tenant_code=request.tenant_code,
                action_request_id=request.id,
                payload={
                    "previous_status": request.status,
                    "note": note,
                    "idempotency_key": request.idempotency_key,
                },
            )
            await audit.record(
                actor_type="staff",
                actor_id=principal.username,
                action="refund_transition",
                tenant_code=request.tenant_code,
                action_request_id=request.id,
                payload={"from": request.status, "to": "provider_pending"},
            )
            outcome = RefundRequeueResult(
                id=request.id,
                status="provider_pending",
                attempts=0,
                staff_username=principal.username,
                order_id=request.order_id,
                amount_bdt=request.amount_bdt,
                requeued_at=datetime.now(UTC),
            )
    if failure is not None:
        raise failure
    if outcome is None:
        raise RuntimeError("refund requeue produced no outcome")
    return outcome
