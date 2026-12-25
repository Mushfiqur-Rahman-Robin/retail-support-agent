"""Policy version API routes (SPEC Section 7, FR-15, FR-26).

Publishing requires the admin role. Listing requires viewer or higher. The
cache invalidation hook is resolved from the application runtime after the
transaction commits, so a publish needs no redeploy or restart.
"""

from datetime import date

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncEngine

from src.api.deps import authenticate_request
from src.api.errors import ApiError
from src.config.enums import StaffRole
from src.domain.errors import PolicyTenantNotFoundError
from src.observability.analytics import record_staff_not_found_attempt
from src.policies.service import (
    PolicyValidationError,
    PolicyVersionRecord,
    list_policy_versions,
    publish_policy,
)


class PolicyPublishIn(BaseModel):
    """Publish payload: full markdown content plus the effective date."""

    model_config = ConfigDict(extra="forbid")

    content: str = Field(min_length=1, max_length=50000)
    effective_from: date


def _version_payload(record: PolicyVersionRecord) -> dict[str, object]:
    """Serialize one policy version record for the staff API."""
    return record.model_dump(mode="json")


def build_policy_routes() -> APIRouter:
    """Build policy publish and listing routes under /api/v1."""
    router = APIRouter(prefix="/api/v1")

    @router.post("/policies/{tenant_code}/versions")
    async def publish_policy_version(
        tenant_code: str, payload: PolicyPublishIn, request: Request
    ) -> JSONResponse:
        """Publish one immutable policy version with an effective date."""
        principal = await authenticate_request(request, StaffRole.ADMIN)
        engine: AsyncEngine = request.app.state.engine
        normalized_tenant = tenant_code.strip().lower()
        if (
            principal.tenant_code is not None
            and principal.tenant_code != normalized_tenant
        ):
            await record_staff_not_found_attempt(
                engine,
                username=principal.username,
                tenant_scope=principal.tenant_code,
                action="policy_publish_attempt_not_found",
                resource_id=normalized_tenant,
            )
            raise ApiError("not_found_in_scope", ["tenant is not in your staff scope"])
        invalidator = getattr(request.app.state, "cache_invalidator", None)
        try:
            record = await publish_policy(
                engine,
                tenant_code=normalized_tenant,
                content=payload.content,
                effective_from=payload.effective_from,
                created_by=principal.username,
                cache_invalidator=invalidator,
            )
        except PolicyValidationError as error:
            raise ApiError("validation_failed", [str(error)]) from None
        except PolicyTenantNotFoundError:
            raise ApiError(
                "unknown_tenant", [f"tenant {normalized_tenant} is not known"]
            ) from None
        return JSONResponse(content=_version_payload(record))

    @router.get("/policies/{tenant_code}/versions")
    async def get_policy_versions(tenant_code: str, request: Request) -> JSONResponse:
        """List policy versions for one tenant for viewer or higher."""
        principal = await authenticate_request(request, StaffRole.VIEWER)
        engine: AsyncEngine = request.app.state.engine
        normalized_tenant = tenant_code.strip().lower()
        if (
            principal.tenant_code is not None
            and principal.tenant_code != normalized_tenant
        ):
            await record_staff_not_found_attempt(
                engine,
                username=principal.username,
                tenant_scope=principal.tenant_code,
                action="policy_list_attempt_not_found",
                resource_id=normalized_tenant,
            )
            raise ApiError("not_found_in_scope", ["tenant is not in your staff scope"])
        try:
            versions = await list_policy_versions(engine, normalized_tenant)
        except PolicyTenantNotFoundError:
            raise ApiError(
                "unknown_tenant", [f"tenant {normalized_tenant} is not known"]
            ) from None
        return JSONResponse(
            content={
                "tenant_code": normalized_tenant,
                "versions": [_version_payload(record) for record in versions],
            }
        )

    return router
