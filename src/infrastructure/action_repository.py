"""Refund action request, approval, provider call and outbox persistence.

Every query carries its tenant scope where a staff or customer boundary
applies (FR-04, ED-19). Money amounts are integer BDT and the idempotency key
is stored when the request row is created, never changed afterwards (FR-12).
"""

import json
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, ConfigDict
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

INSERT_ACTION_REQUEST_SQL = text(
    """
    INSERT INTO action_requests (id, tenant_code, order_tenant_code, order_id,
                                 customer_phone_e164, type, amount_bdt, reason,
                                 status, idempotency_key, attempts,
                                 threshold_bdt, requesting_event_id,
                                 policy_version_id, created_at, updated_at)
    VALUES (CAST(:id AS uuid), :tenant_code, :order_tenant_code, :order_id,
            :customer_phone_e164, :type, :amount_bdt, :reason, :status,
            :idempotency_key, 0, :threshold_bdt, :requesting_event_id,
            :policy_version_id, now(), now())
    RETURNING id, tenant_code, order_tenant_code, order_id, customer_phone_e164, type, amount_bdt, reason, status, idempotency_key, attempts, next_retry_at, threshold_bdt, requesting_event_id, policy_version_id, created_at, updated_at, vision_verdict::text, vision_reason, image_reference, image_media_type, vision_checked_at
    """
)

SELECT_ACTION_REQUEST_SQL = text(
    """
    SELECT id, tenant_code, order_tenant_code, order_id, customer_phone_e164, type, amount_bdt, reason, status, idempotency_key, attempts, next_retry_at, threshold_bdt, requesting_event_id, policy_version_id, created_at, updated_at, vision_verdict::text, vision_reason, image_reference, image_media_type, vision_checked_at
    FROM action_requests
    WHERE id = CAST(:action_request_id AS uuid)
    """
)

SELECT_ACTION_REQUEST_SCOPED_SQL = text(
    """
    SELECT id, tenant_code, order_tenant_code, order_id, customer_phone_e164, type, amount_bdt, reason, status, idempotency_key, attempts, next_retry_at, threshold_bdt, requesting_event_id, policy_version_id, created_at, updated_at, vision_verdict::text, vision_reason, image_reference, image_media_type, vision_checked_at
    FROM action_requests
    WHERE id = CAST(:action_request_id AS uuid)
      AND tenant_code = :tenant_code
    """
)

SELECT_ACTION_REQUEST_SCOPED_FOR_UPDATE_SQL = text(
    """
    SELECT id, tenant_code, order_tenant_code, order_id, customer_phone_e164, type, amount_bdt, reason, status, idempotency_key, attempts, next_retry_at, threshold_bdt, requesting_event_id, policy_version_id, created_at, updated_at, vision_verdict::text, vision_reason, image_reference, image_media_type, vision_checked_at
    FROM action_requests
    WHERE id = CAST(:action_request_id AS uuid)
      AND tenant_code = :tenant_code
    FOR UPDATE
    """
)

SELECT_ACTION_REQUEST_FOR_UPDATE_SQL = text(
    """
    SELECT id, tenant_code, order_tenant_code, order_id, customer_phone_e164, type, amount_bdt, reason, status, idempotency_key, attempts, next_retry_at, threshold_bdt, requesting_event_id, policy_version_id, created_at, updated_at, vision_verdict::text, vision_reason, image_reference, image_media_type, vision_checked_at
    FROM action_requests
    WHERE id = CAST(:action_request_id AS uuid)
    FOR UPDATE
    """
)

SELECT_LATEST_REFUND_SQL = text(
    """
    SELECT id, tenant_code, order_tenant_code, order_id, customer_phone_e164, type, amount_bdt, reason, status, idempotency_key, attempts, next_retry_at, threshold_bdt, requesting_event_id, policy_version_id, created_at, updated_at, vision_verdict::text, vision_reason, image_reference, image_media_type, vision_checked_at
    FROM action_requests
    WHERE tenant_code = :tenant_code
      AND order_tenant_code = :tenant_code
      AND order_id = :order_id
      AND customer_phone_e164 = :customer_phone_e164
      AND type = 'refund'
    ORDER BY created_at DESC, id DESC
    LIMIT 1
    """
)

UPDATE_STATUS_SQL = text(
    """
    UPDATE action_requests
    SET status = :status, updated_at = now()
    WHERE id = CAST(:action_request_id AS uuid)
    """
)

UPDATE_PROVIDER_RECOVERY_SQL = text(
    """
    UPDATE action_requests
    SET status = :status,
        attempts = :attempts,
        next_retry_at = :next_retry_at,
        updated_at = now()
    WHERE id = CAST(:action_request_id AS uuid)
    """
)

UPDATE_VISION_ASSESSMENT_SQL = text(
    """
    UPDATE action_requests
    SET vision_verdict = CAST(:vision_verdict AS vision_verdict),
        vision_reason = :vision_reason,
        image_reference = :image_reference,
        image_media_type = :image_media_type,
        vision_checked_at = now(),
        updated_at = now()
    WHERE id = CAST(:action_request_id AS uuid)
    """
)

INSERT_APPROVAL_SQL = text(
    """
    INSERT INTO approvals (action_request_id, staff_username, decision, note,
                           request_version)
    VALUES (CAST(:action_request_id AS uuid), :staff_username, :decision,
            :note, :request_version)
    RETURNING id
    """
)

SELECT_APPROVAL_QUEUE_SQL = text(
    """
    SELECT a.id, a.tenant_code, a.order_tenant_code, a.order_id,
           a.customer_phone_e164, a.type, a.amount_bdt, a.reason, a.status,
           a.threshold_bdt, a.requesting_event_id, a.policy_version_id,
           a.created_at, a.updated_at, o.item, o.status AS order_status,
           EXTRACT(EPOCH FROM (now() - a.created_at)) AS pending_age_seconds,
           a.vision_verdict::text AS vision_verdict, a.vision_reason,
           a.image_reference, a.vision_checked_at
    FROM action_requests a
    JOIN orders o
      ON o.tenant_code = a.order_tenant_code AND o.order_id = a.order_id
    WHERE (CAST(:tenant_code AS text) IS NULL OR a.tenant_code = CAST(:tenant_code AS text))
      AND (CAST(:status AS text) IS NULL
           OR a.status = CAST(CAST(:status AS text) AS action_status))
    ORDER BY a.created_at ASC, a.id ASC
    """
)

INSERT_OUTBOX_SQL = text(
    """
    INSERT INTO outbox (topic, payload, status, run_after)
    VALUES (:topic, CAST(:payload AS jsonb), 'pending',
            COALESCE(CAST(:run_after AS timestamptz), now()))
    RETURNING id
    """
)

SELECT_MAX_PROVIDER_ATTEMPT_SQL = text(
    """
    SELECT COALESCE(MAX(attempt), 0)
    FROM provider_calls
    WHERE action_request_id = CAST(:action_request_id AS uuid)
    """
)

INSERT_PROVIDER_CALL_SQL = text(
    """
    INSERT INTO provider_calls (action_request_id, attempt, idempotency_key,
                                outcome, http_status, refund_id, latency_ms)
    VALUES (CAST(:action_request_id AS uuid), :attempt, :idempotency_key,
            :outcome, :http_status, :refund_id, :latency_ms)
    RETURNING id
    """
)

SELECT_PROVIDER_CALLS_SQL = text(
    """
    SELECT id, action_request_id, attempt, idempotency_key, outcome,
           http_status, refund_id, latency_ms, created_at
    FROM provider_calls
    WHERE action_request_id = CAST(:action_request_id AS uuid)
    ORDER BY attempt ASC, id ASC
    """
)


class ActionRequestRecord(BaseModel):
    """One action_requests row typed at the persistence boundary."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str
    tenant_code: str
    order_tenant_code: str
    order_id: str
    customer_phone_e164: str
    type: str
    amount_bdt: int
    reason: str
    status: str
    idempotency_key: str
    attempts: int
    next_retry_at: datetime | None
    threshold_bdt: int
    requesting_event_id: int
    policy_version_id: int
    created_at: datetime
    updated_at: datetime
    vision_verdict: str | None = None
    vision_reason: str | None = None
    image_reference: str | None = None
    image_media_type: str | None = None
    vision_checked_at: datetime | None = None

    @classmethod
    def from_row(cls, row: Any) -> "ActionRequestRecord":  # noqa: ANN401
        """Build the typed record from one driver row."""
        return cls(
            id=str(row.id),
            tenant_code=str(row.tenant_code),
            order_tenant_code=str(row.order_tenant_code),
            order_id=str(row.order_id),
            customer_phone_e164=str(row.customer_phone_e164),
            type=str(row.type),
            amount_bdt=int(row.amount_bdt),
            reason=str(row.reason),
            status=str(row.status),
            idempotency_key=str(row.idempotency_key),
            attempts=int(row.attempts),
            next_retry_at=row.next_retry_at,
            threshold_bdt=int(row.threshold_bdt),
            requesting_event_id=int(row.requesting_event_id),
            policy_version_id=int(row.policy_version_id),
            created_at=row.created_at,
            updated_at=row.updated_at,
            vision_verdict=(
                None if row.vision_verdict is None else str(row.vision_verdict)
            ),
            vision_reason=(
                None if row.vision_reason is None else str(row.vision_reason)
            ),
            image_reference=(
                None if row.image_reference is None else str(row.image_reference)
            ),
            image_media_type=(
                None if row.image_media_type is None else str(row.image_media_type)
            ),
            vision_checked_at=row.vision_checked_at,
        )


class ApprovalQueueItem(BaseModel):
    """One queue row with order facts and pending age (FR-11, FR-24)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str
    tenant_code: str
    order_tenant_code: str
    order_id: str
    item: str
    order_status: str
    customer_phone_e164: str
    type: str
    amount_bdt: int
    reason: str
    status: str
    threshold_bdt: int
    requesting_event_id: int
    policy_version_id: int
    created_at: datetime
    updated_at: datetime
    pending_age_seconds: int
    vision_verdict: str | None = None
    vision_reason: str | None = None
    image_reference: str | None = None
    vision_checked_at: datetime | None = None

    @classmethod
    def from_row(cls, row: Any) -> "ApprovalQueueItem":  # noqa: ANN401
        """Build the typed queue item from one joined row."""
        return cls(
            id=str(row.id),
            tenant_code=str(row.tenant_code),
            order_tenant_code=str(row.order_tenant_code),
            order_id=str(row.order_id),
            item=str(row.item),
            order_status=str(row.order_status),
            customer_phone_e164=str(row.customer_phone_e164),
            type=str(row.type),
            amount_bdt=int(row.amount_bdt),
            reason=str(row.reason),
            status=str(row.status),
            threshold_bdt=int(row.threshold_bdt),
            requesting_event_id=int(row.requesting_event_id),
            policy_version_id=int(row.policy_version_id),
            created_at=row.created_at,
            updated_at=row.updated_at,
            pending_age_seconds=max(0, int(float(row.pending_age_seconds or 0))),
            vision_verdict=(
                None
                if getattr(row, "vision_verdict", None) is None
                else str(row.vision_verdict)
            ),
            vision_reason=(
                None
                if getattr(row, "vision_reason", None) is None
                else str(row.vision_reason)
            ),
            image_reference=(
                None
                if getattr(row, "image_reference", None) is None
                else str(row.image_reference)
            ),
            vision_checked_at=getattr(row, "vision_checked_at", None),
        )


class ProviderCallRecord(BaseModel):
    """One provider_calls attempt row."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: int
    action_request_id: str
    attempt: int
    idempotency_key: str
    outcome: str
    http_status: int | None
    refund_id: str | None
    latency_ms: int | None
    created_at: datetime

    @classmethod
    def from_row(cls, row: Any) -> "ProviderCallRecord":  # noqa: ANN401
        """Build the typed provider call from one driver row."""
        return cls(
            id=int(row.id),
            action_request_id=str(row.action_request_id),
            attempt=int(row.attempt),
            idempotency_key=str(row.idempotency_key),
            outcome=str(row.outcome),
            http_status=None if row.http_status is None else int(row.http_status),
            refund_id=None if row.refund_id is None else str(row.refund_id),
            latency_ms=None if row.latency_ms is None else int(row.latency_ms),
            created_at=row.created_at,
        )


class ActionRepository:
    """Tenant scoped persistence for refund action requests and approvals."""

    def __init__(self, connection: AsyncConnection) -> None:
        """Bind the repository to one transaction connection."""
        self._connection = connection

    async def insert_action_request(
        self,
        *,
        tenant_code: str,
        order_tenant_code: str,
        order_id: str,
        customer_phone_e164: str,
        action_type: str,
        amount_bdt: int,
        reason: str,
        status: str,
        idempotency_key: str,
        threshold_bdt: int,
        requesting_event_id: int,
        policy_version_id: int,
        action_request_id: str | None = None,
    ) -> ActionRequestRecord:
        """Insert the request row and return its persisted state."""
        record_id = action_request_id or str(uuid4())
        rows = await self._connection.execute(
            INSERT_ACTION_REQUEST_SQL,
            {
                "id": record_id,
                "tenant_code": tenant_code,
                "order_tenant_code": order_tenant_code,
                "order_id": order_id,
                "customer_phone_e164": customer_phone_e164,
                "type": action_type,
                "amount_bdt": amount_bdt,
                "reason": reason,
                "status": status,
                "idempotency_key": idempotency_key,
                "threshold_bdt": threshold_bdt,
                "requesting_event_id": requesting_event_id,
                "policy_version_id": policy_version_id,
            },
        )
        return ActionRequestRecord.from_row(rows.first())

    async def get_action_request(
        self,
        action_request_id: str,
        tenant_code: str | None = None,
    ) -> ActionRequestRecord | None:
        """Read one request by id, optionally scoped to a tenant."""
        if tenant_code is None:
            rows = await self._connection.execute(
                SELECT_ACTION_REQUEST_SQL, {"action_request_id": action_request_id}
            )
        else:
            rows = await self._connection.execute(
                SELECT_ACTION_REQUEST_SCOPED_SQL,
                {
                    "action_request_id": action_request_id,
                    "tenant_code": tenant_code,
                },
            )
        row = rows.first()
        if row is None:
            return None
        return ActionRequestRecord(
            id=str(row.id),
            tenant_code=str(row.tenant_code),
            order_tenant_code=str(row.order_tenant_code),
            order_id=str(row.order_id),
            customer_phone_e164=str(row.customer_phone_e164),
            type=str(row.type),
            amount_bdt=int(row.amount_bdt),
            reason=str(row.reason),
            status=str(row.status),
            idempotency_key=str(row.idempotency_key),
            attempts=int(row.attempts),
            next_retry_at=row.next_retry_at,
            threshold_bdt=int(row.threshold_bdt),
            requesting_event_id=int(row.requesting_event_id),
            policy_version_id=int(row.policy_version_id),
            created_at=row.created_at,
            updated_at=row.updated_at,
            vision_verdict=(
                None
                if getattr(row, "vision_verdict", None) is None
                else str(row.vision_verdict)
            ),
            vision_reason=(
                None
                if getattr(row, "vision_reason", None) is None
                else str(row.vision_reason)
            ),
            image_reference=(
                None
                if getattr(row, "image_reference", None) is None
                else str(row.image_reference)
            ),
            image_media_type=(
                None
                if getattr(row, "image_media_type", None) is None
                else str(row.image_media_type)
            ),
            vision_checked_at=getattr(row, "vision_checked_at", None),
        )

    async def get_action_request_for_update(
        self,
        action_request_id: str,
        tenant_code: str | None = None,
    ) -> ActionRequestRecord | None:
        """Read one request under a row lock for the approval decision."""
        if tenant_code is None:
            rows = await self._connection.execute(
                SELECT_ACTION_REQUEST_FOR_UPDATE_SQL,
                {"action_request_id": action_request_id},
            )
        else:
            rows = await self._connection.execute(
                SELECT_ACTION_REQUEST_SCOPED_FOR_UPDATE_SQL,
                {
                    "action_request_id": action_request_id,
                    "tenant_code": tenant_code,
                },
            )
        row = rows.first()
        if row is None:
            return None
        return ActionRequestRecord(
            id=str(row.id),
            tenant_code=str(row.tenant_code),
            order_tenant_code=str(row.order_tenant_code),
            order_id=str(row.order_id),
            customer_phone_e164=str(row.customer_phone_e164),
            type=str(row.type),
            amount_bdt=int(row.amount_bdt),
            reason=str(row.reason),
            status=str(row.status),
            idempotency_key=str(row.idempotency_key),
            attempts=int(row.attempts),
            next_retry_at=row.next_retry_at,
            threshold_bdt=int(row.threshold_bdt),
            requesting_event_id=int(row.requesting_event_id),
            policy_version_id=int(row.policy_version_id),
            created_at=row.created_at,
            updated_at=row.updated_at,
            vision_verdict=(
                None
                if getattr(row, "vision_verdict", None) is None
                else str(row.vision_verdict)
            ),
            vision_reason=(
                None
                if getattr(row, "vision_reason", None) is None
                else str(row.vision_reason)
            ),
            image_reference=(
                None
                if getattr(row, "image_reference", None) is None
                else str(row.image_reference)
            ),
            image_media_type=(
                None
                if getattr(row, "image_media_type", None) is None
                else str(row.image_media_type)
            ),
            vision_checked_at=getattr(row, "vision_checked_at", None),
        )

    async def get_latest_refund_for_order(
        self, tenant_code: str, order_id: str, customer_phone_e164: str
    ) -> ActionRequestRecord | None:
        """Return the latest refund request for one owned order, if any."""
        rows = await self._connection.execute(
            SELECT_LATEST_REFUND_SQL,
            {
                "tenant_code": tenant_code,
                "order_id": order_id,
                "customer_phone_e164": customer_phone_e164,
            },
        )
        row = rows.first()
        if row is None:
            return None
        return ActionRequestRecord(
            id=str(row.id),
            tenant_code=str(row.tenant_code),
            order_tenant_code=str(row.order_tenant_code),
            order_id=str(row.order_id),
            customer_phone_e164=str(row.customer_phone_e164),
            type=str(row.type),
            amount_bdt=int(row.amount_bdt),
            reason=str(row.reason),
            status=str(row.status),
            idempotency_key=str(row.idempotency_key),
            attempts=int(row.attempts),
            next_retry_at=row.next_retry_at,
            threshold_bdt=int(row.threshold_bdt),
            requesting_event_id=int(row.requesting_event_id),
            policy_version_id=int(row.policy_version_id),
            created_at=row.created_at,
            updated_at=row.updated_at,
            vision_verdict=(
                None
                if getattr(row, "vision_verdict", None) is None
                else str(row.vision_verdict)
            ),
            vision_reason=(
                None
                if getattr(row, "vision_reason", None) is None
                else str(row.vision_reason)
            ),
            image_reference=(
                None
                if getattr(row, "image_reference", None) is None
                else str(row.image_reference)
            ),
            image_media_type=(
                None
                if getattr(row, "image_media_type", None) is None
                else str(row.image_media_type)
            ),
            vision_checked_at=getattr(row, "vision_checked_at", None),
        )

    async def update_status(self, action_request_id: str, status: str) -> None:
        """Advance one request's state with updated_at maintained."""
        await self._connection.execute(
            UPDATE_STATUS_SQL,
            {"action_request_id": action_request_id, "status": status},
        )

    async def record_vision_assessment(
        self,
        action_request_id: str,
        *,
        verdict: str,
        reason: str,
        image_reference: str,
        media_type: str,
    ) -> None:
        """Record the damage photo verdict before refund approval (ED-52)."""
        await self._connection.execute(
            UPDATE_VISION_ASSESSMENT_SQL,
            {
                "action_request_id": action_request_id,
                "vision_verdict": verdict,
                "vision_reason": reason,
                "image_reference": image_reference,
                "image_media_type": media_type,
            },
        )

    async def update_provider_state(
        self,
        action_request_id: str,
        *,
        status: str,
        attempts: int,
        next_retry_at: datetime | None,
    ) -> None:
        """Update worker owned retry fields for one request."""
        await self._connection.execute(
            UPDATE_PROVIDER_RECOVERY_SQL,
            {
                "action_request_id": action_request_id,
                "status": status,
                "attempts": attempts,
                "next_retry_at": next_retry_at,
            },
        )

    async def insert_approval(
        self,
        *,
        action_request_id: str,
        staff_username: str,
        decision: str,
        note: str,
        request_version: int,
    ) -> int:
        """Insert one staff approval row behind the unique version guard."""
        rows = await self._connection.execute(
            INSERT_APPROVAL_SQL,
            {
                "action_request_id": action_request_id,
                "staff_username": staff_username,
                "decision": decision,
                "note": note,
                "request_version": request_version,
            },
        )
        return int(rows.scalar_one())

    async def list_approval_queue(
        self,
        *,
        tenant_code: str | None,
        status: str | None,
    ) -> list[ApprovalQueueItem]:
        """List queue items scoped by tenant and optional status."""
        rows = await self._connection.execute(
            SELECT_APPROVAL_QUEUE_SQL,
            {"tenant_code": tenant_code, "status": status},
        )
        return [ApprovalQueueItem.from_row(row) for row in rows.fetchall()]

    async def enqueue_outbox(
        self,
        topic: str,
        payload: dict[str, object],
        run_after: datetime | None = None,
    ) -> int:
        """Insert one outbox job in the caller's transaction."""
        rows = await self._connection.execute(
            INSERT_OUTBOX_SQL,
            {
                "topic": topic,
                "payload": json.dumps(payload),
                "run_after": run_after or datetime.now(UTC),
            },
        )
        return int(rows.scalar_one())

    async def insert_provider_call(
        self,
        *,
        action_request_id: str,
        attempt: int,
        idempotency_key: str,
        outcome: str,
        http_status: int | None,
        refund_id: str | None,
        latency_ms: int,
    ) -> int:
        """Record one provider attempt row with monotonic stored attempt number."""
        previous_rows = await self._connection.execute(
            SELECT_MAX_PROVIDER_ATTEMPT_SQL,
            {"action_request_id": action_request_id},
        )
        previous_attempt = int(previous_rows.scalar_one())
        stored_attempt = max(attempt, previous_attempt + 1)
        rows = await self._connection.execute(
            INSERT_PROVIDER_CALL_SQL,
            {
                "action_request_id": action_request_id,
                "attempt": stored_attempt,
                "idempotency_key": idempotency_key,
                "outcome": outcome,
                "http_status": http_status,
                "refund_id": refund_id,
                "latency_ms": latency_ms,
            },
        )
        return int(rows.scalar_one())

    async def list_provider_calls(
        self, action_request_id: str
    ) -> list[ProviderCallRecord]:
        """List provider attempts for one request in attempt order."""
        rows = await self._connection.execute(
            SELECT_PROVIDER_CALLS_SQL,
            {"action_request_id": action_request_id},
        )
        return [ProviderCallRecord.from_row(row) for row in rows.fetchall()]
