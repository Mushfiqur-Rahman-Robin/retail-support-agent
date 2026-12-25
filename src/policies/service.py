"""Policy publish and resolution service (POL-1, FR-14, FR-15).

Resolution happens once at the start of a decision and the returned facts
stay pinned for that decision even if a publish commits mid-flight (EC-P-12).
Publishing validates content, writes the immutable row and an audit record
in one transaction, then calls the cache invalidation hook after commit.
"""

from collections.abc import Awaitable, Callable
from datetime import date

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from src.domain.errors import PolicyTenantNotFoundError
from src.infrastructure.audit_repository import AuditRepository
from src.infrastructure.policy_repository import PolicyRepository, PolicyVersionRecord
from src.observability import get_logger
from src.policies.facts import (
    PolicyContentError,
    PolicyFacts,
    build_policy_facts,
    parse_policy_content,
)

logger = get_logger(__name__)

__all__ = [
    "PolicyValidationError",
    "PolicyVersionRecord",
    "list_policy_versions",
    "list_tenant_codes",
    "publish_policy",
    "resolve_policy",
]

CacheInvalidator = Callable[[str], Awaitable[None]]
"""Async hook invoked after a policy publish to invalidate the tenant cache."""


class PolicyValidationError(Exception):
    """Policy content or effective date failed publish validation."""


async def resolve_policy(
    connection: AsyncConnection,
    tenant_code: str,
    decision_date: date,
) -> PolicyFacts | None:
    """Resolve and parse the effective policy version for one decision."""
    record = await PolicyRepository(connection).get_effective_version(
        tenant_code, decision_date
    )
    if record is None:
        return None
    return build_policy_facts(
        tenant_code=record.tenant_code,
        policy_version_id=record.id,
        version=record.version,
        effective_from=record.effective_from,
        content=record.content,
    )


async def publish_policy(
    engine: AsyncEngine,
    *,
    tenant_code: str,
    content: str,
    effective_from: date,
    created_by: str,
    cache_invalidator: CacheInvalidator | None = None,
) -> PolicyVersionRecord:
    """Validate, persist and audit one immutable policy version."""
    try:
        parse_policy_content(content)
    except PolicyContentError as error:
        raise PolicyValidationError(str(error)) from error
    try:
        async with engine.begin() as connection:
            repository = PolicyRepository(connection)
            record = await repository.publish_version(
                tenant_code=tenant_code,
                content=content,
                effective_from=effective_from,
                created_by=created_by,
            )
            await AuditRepository(connection).record(
                actor_type="staff",
                actor_id=created_by,
                action="policy_published",
                tenant_code=tenant_code,
                payload={
                    "policy_version_id": record.id,
                    "version": record.version,
                    "effective_from": effective_from.isoformat(),
                },
            )
    except PolicyTenantNotFoundError:
        raise
    if cache_invalidator is not None:
        try:
            await cache_invalidator(tenant_code)
        except Exception as error:  # noqa: BLE001 - namespace key already versions
            logger.warning(
                "policy.cache_invalidation_failed",
                tenant=tenant_code,
                error_type=type(error).__name__,
            )
    return record


async def list_tenant_codes(engine: AsyncEngine) -> list[str]:
    """Return every known tenant code in stable alphabetical order."""
    async with engine.connect() as connection:
        rows = await connection.execute(text("SELECT code FROM tenants ORDER BY code"))
        return [str(row[0]) for row in rows.fetchall()]


async def list_policy_versions(
    engine: AsyncEngine, tenant_code: str
) -> list[PolicyVersionRecord]:
    """List versions for a known tenant, raising for an unknown tenant."""
    async with engine.connect() as connection:
        repository = PolicyRepository(connection)
        versions = await repository.list_versions(tenant_code)
        if not versions:
            tenants = await connection.execute(
                text("SELECT code FROM tenants WHERE code = :tenant_code"),
                {"tenant_code": tenant_code},
            )
            if tenants.first() is None:
                raise PolicyTenantNotFoundError(tenant_code)
        return versions
