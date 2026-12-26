"""Generic append only audit writer (FR-19, SPEC Section 6).

Every decision, money transition, staff action, login and policy publish
writes its audit row through this repository in the same transaction as the
state change it explains.
"""

import json
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

INSERT_AUDIT_SQL = text(
    """
    INSERT INTO audit_events (actor_type, actor_id, tenant_code, event_id,
                              action_request_id, decision_id, action, payload)
    VALUES (:actor_type, :actor_id, :tenant_code, :event_id,
            :action_request_id, :decision_id, :action, CAST(:payload AS jsonb))
    """
)

PHOTO_REQUIREMENT_EXISTS_SQL = text(
    """
    SELECT EXISTS (
        SELECT 1
        FROM audit_events a
        JOIN events e ON e.id = a.event_id
        WHERE a.tenant_code = :tenant_code
          AND e.tenant_code = :tenant_code
          AND e.from_phone_e164 = :phone_e164
          AND a.action = 'refund_photo_required'
          AND a.payload->>'order_id' = :order_id
    )
    """
)


class AuditRepository:
    """Append only audit row writer bound to one transaction."""

    def __init__(self, connection: AsyncConnection) -> None:
        """Bind the repository to the current transaction connection."""
        self._connection = connection

    async def record(
        self,
        *,
        actor_type: str,
        actor_id: str,
        action: str,
        tenant_code: str | None = None,
        event_id: int | None = None,
        action_request_id: str | None = None,
        decision_id: int | None = None,
        payload: dict[str, Any] | None = None,
    ) -> None:
        """Insert one audit row; the database trigger blocks later edits."""
        await self._connection.execute(
            INSERT_AUDIT_SQL,
            {
                "actor_type": actor_type,
                "actor_id": actor_id,
                "tenant_code": tenant_code,
                "event_id": event_id,
                "action_request_id": action_request_id,
                "decision_id": decision_id,
                "action": action,
                "payload": json.dumps(payload or {}, default=str),
            },
        )

    async def has_photo_requirement_for_order(
        self,
        *,
        tenant_code: str,
        phone_e164: str,
        order_id: str,
    ) -> bool:
        """Whether this customer was already asked for a photo on the order."""
        rows = await self._connection.execute(
            PHOTO_REQUIREMENT_EXISTS_SQL,
            {
                "tenant_code": tenant_code,
                "phone_e164": phone_e164,
                "order_id": order_id,
            },
        )
        return bool(rows.scalar_one())
