"""Policy version persistence (POL-1, FR-15, ED-19).

Published versions are immutable rows with effective dates. Publish takes a
row lock on the tenant so version numbers stay unique; the resolver picks
the newest version whose effective_from is not in the future, breaking ties
by created_at then id (EC-P-11).
"""

from datetime import date, datetime
from typing import Any

from pydantic import BaseModel, ConfigDict
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from src.domain.errors import PolicyTenantNotFoundError

SELECT_EFFECTIVE_POLICY_SQL = text(
    """
    SELECT id, tenant_code, version, content, effective_from, active,
           created_by, created_at
    FROM policy_versions
    WHERE tenant_code = :tenant_code AND effective_from <= :decision_date
    ORDER BY effective_from DESC, created_at DESC, id DESC
    LIMIT 1
    """
)

SELECT_POLICY_BY_ID_SQL = text(
    """
    SELECT id, tenant_code, version, content, effective_from, active,
           created_by, created_at
    FROM policy_versions
    WHERE id = :policy_id
    """
)

LIST_POLICY_VERSIONS_SQL = text(
    """
    SELECT id, tenant_code, version, content, effective_from, active,
           created_by, created_at
    FROM policy_versions
    WHERE tenant_code = :tenant_code
    ORDER BY version DESC, id DESC
    """
)

LOCK_TENANT_SQL = text("SELECT code FROM tenants WHERE code = :tenant_code FOR UPDATE")

MAX_VERSION_SQL = text(
    "SELECT COALESCE(MAX(version), 0) FROM policy_versions "
    "WHERE tenant_code = :tenant_code"
)

INSERT_POLICY_VERSION_SQL = text(
    """
    INSERT INTO policy_versions (tenant_code, version, content, effective_from,
                                 active, created_by)
    VALUES (:tenant_code, :version, :content, :effective_from, true, :created_by)
    RETURNING id, tenant_code, version, content, effective_from, active,
              created_by, created_at
    """
)


class PolicyVersionRecord(BaseModel):
    """One immutable policy version row typed at the persistence boundary."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: int
    tenant_code: str
    version: int
    content: str
    effective_from: date
    active: bool
    created_by: str
    created_at: datetime

    @classmethod
    def from_row(cls, row: Any) -> "PolicyVersionRecord":  # noqa: ANN401
        """Build the typed record from one driver row."""
        return cls(
            id=int(row.id),
            tenant_code=str(row.tenant_code),
            version=int(row.version),
            content=str(row.content),
            effective_from=row.effective_from,
            active=bool(row.active),
            created_by=str(row.created_by),
            created_at=row.created_at,
        )


class PolicyRepository:
    """Policy version reads and immutable inserts."""

    def __init__(self, connection: AsyncConnection) -> None:
        """Bind the repository to one transaction connection."""
        self._connection = connection

    async def get_effective_version(
        self, tenant_code: str, decision_date: date
    ) -> PolicyVersionRecord | None:
        """Resolve the effective version for a tenant and decision date."""
        rows = await self._connection.execute(
            SELECT_EFFECTIVE_POLICY_SQL,
            {"tenant_code": tenant_code, "decision_date": decision_date},
        )
        row = rows.first()
        return None if row is None else PolicyVersionRecord.from_row(row)

    async def get_version_by_id(self, policy_id: int) -> PolicyVersionRecord | None:
        """Read one policy version by id."""
        rows = await self._connection.execute(
            SELECT_POLICY_BY_ID_SQL, {"policy_id": policy_id}
        )
        row = rows.first()
        return None if row is None else PolicyVersionRecord.from_row(row)

    async def list_versions(self, tenant_code: str) -> list[PolicyVersionRecord]:
        """List all versions for a tenant newest version first."""
        rows = await self._connection.execute(
            LIST_POLICY_VERSIONS_SQL, {"tenant_code": tenant_code}
        )
        return [PolicyVersionRecord.from_row(row) for row in rows.fetchall()]

    async def publish_version(
        self,
        *,
        tenant_code: str,
        content: str,
        effective_from: date,
        created_by: str,
    ) -> PolicyVersionRecord:
        """Insert one new immutable version, locking the tenant row first."""
        locked = await self._connection.execute(
            LOCK_TENANT_SQL, {"tenant_code": tenant_code}
        )
        if locked.first() is None:
            raise PolicyTenantNotFoundError(tenant_code)
        max_rows = await self._connection.execute(
            MAX_VERSION_SQL, {"tenant_code": tenant_code}
        )
        next_version = int(max_rows.scalar_one()) + 1
        rows = await self._connection.execute(
            INSERT_POLICY_VERSION_SQL,
            {
                "tenant_code": tenant_code,
                "version": next_version,
                "content": content,
                "effective_from": effective_from,
                "created_by": created_by,
            },
        )
        return PolicyVersionRecord.from_row(rows.first())
