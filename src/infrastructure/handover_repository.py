"""Handover record persistence (FR-10, ED-19)."""

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

SELECT_OPEN_HANDOVER_SQL = text(
    """
    SELECT id, tenant_code, phone_e164, reason, priority, requesting_event_id,
           state, created_at
    FROM handovers
    WHERE tenant_code = :tenant_code AND phone_e164 = :phone_e164
      AND state IN ('open', 'acknowledged')
    ORDER BY created_at DESC, id DESC
    LIMIT 1
    """
)

INSERT_HANDOVER_SQL = text(
    """
    INSERT INTO handovers (tenant_code, phone_e164, reason, priority,
                           requesting_event_id)
    VALUES (:tenant_code, :phone_e164, :reason, :priority,
            :requesting_event_id)
    RETURNING id, tenant_code, phone_e164, reason, priority,
              requesting_event_id, state, created_at
    """
)


class HandoverRecord(BaseModel):
    """One handover row typed at the persistence boundary."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: int
    tenant_code: str
    phone_e164: str
    reason: str
    priority: str
    requesting_event_id: int
    state: str
    created_at: datetime

    @classmethod
    def from_row(cls, row: Any) -> "HandoverRecord":  # noqa: ANN401
        """Build the typed record from one driver row."""
        return cls(
            id=int(row.id),
            tenant_code=str(row.tenant_code),
            phone_e164=str(row.phone_e164),
            reason=str(row.reason),
            priority=str(row.priority),
            requesting_event_id=int(row.requesting_event_id),
            state=str(row.state),
            created_at=row.created_at,
        )


class HandoverRepository:
    """Tenant and phone scoped handover persistence."""

    def __init__(self, connection: AsyncConnection) -> None:
        """Bind the repository to one transaction connection."""
        self._connection = connection

    async def find_open(
        self, tenant_code: str, phone_e164: str
    ) -> HandoverRecord | None:
        """Return the latest open handover for the identity, if any."""
        rows = await self._connection.execute(
            SELECT_OPEN_HANDOVER_SQL,
            {"tenant_code": tenant_code, "phone_e164": phone_e164},
        )
        row = rows.first()
        return None if row is None else HandoverRecord.from_row(row)

    async def create(
        self,
        *,
        tenant_code: str,
        phone_e164: str,
        reason: str,
        priority: str,
        requesting_event_id: int,
    ) -> HandoverRecord:
        """Insert one handover record for the requesting event."""
        rows = await self._connection.execute(
            INSERT_HANDOVER_SQL,
            {
                "tenant_code": tenant_code,
                "phone_e164": phone_e164,
                "reason": reason,
                "priority": priority,
                "requesting_event_id": requesting_event_id,
            },
        )
        return HandoverRecord.from_row(rows.first())
