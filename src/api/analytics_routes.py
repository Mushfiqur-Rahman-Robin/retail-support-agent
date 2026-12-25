"""Analytics, ingestion report and audit provenance API routes (ANL-1)."""

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncEngine

from src.api.deps import authenticate_request
from src.api.errors import ApiError
from src.config import get_settings
from src.config.enums import StaffRole
from src.domain.errors import InvalidPhoneError
from src.domain.phone import normalize_bangladeshi_phone
from src.observability.analytics import (
    NotFoundInScopeError,
    get_analytics_summary,
    get_customer_analytics,
    get_decision_audit,
    get_ingestion_reports,
    get_refund_provenance,
    record_staff_not_found_attempt,
)


def _parse_decision_pk(raw: str) -> int | None:
    """Parse dec_123 or 123 into a positive decision primary key."""
    candidate = raw.strip()
    if candidate.startswith("dec_"):
        candidate = candidate[4:]
    if not candidate.isdigit():
        return None
    value = int(candidate)
    return value if value > 0 else None


def build_analytics_routes() -> APIRouter:
    """Build analytics, ingestion, provenance and decision audit routes."""
    router = APIRouter(prefix="/api/v1")

    @router.get("/analytics/summary")
    async def analytics_summary(request: Request, window: str = "24h") -> JSONResponse:
        """Return per brand and total KPI aggregates for viewer or higher."""
        principal = await authenticate_request(request, StaffRole.VIEWER)
        engine: AsyncEngine = request.app.state.engine
        try:
            summary = await get_analytics_summary(
                engine,
                window=window,
                tenant_scope=principal.tenant_code,
                settings=get_settings(),
            )
        except ValueError as error:
            raise ApiError("validation_failed", [str(error)]) from None
        return JSONResponse(content=summary.model_dump(mode="json"))

    @router.get("/analytics/customer/{phone}")
    async def analytics_customer(
        phone: str, request: Request, window: str = "24h"
    ) -> JSONResponse:
        """Return the admin per customer drilldown."""
        principal = await authenticate_request(request, StaffRole.ADMIN)
        try:
            normalized_phone = normalize_bangladeshi_phone(phone)
        except InvalidPhoneError:
            raise ApiError(
                "bad_phone", ["phone is not a valid Bangladeshi number"]
            ) from None
        engine: AsyncEngine = request.app.state.engine
        try:
            result = await get_customer_analytics(
                engine,
                phone_e164=normalized_phone,
                window=window,
                tenant_scope=principal.tenant_code,
                settings=get_settings(),
            )
        except ValueError as error:
            raise ApiError("validation_failed", [str(error)]) from None
        return JSONResponse(content=result.model_dump(mode="json"))

    @router.get("/ingestion/reports")
    async def ingestion_reports(request: Request) -> JSONResponse:
        """Return the latest global ingestion run for group scope staff only."""
        principal = await authenticate_request(request, StaffRole.VIEWER)
        if principal.tenant_code is not None:
            raise ApiError(
                "forbidden",
                ["ingestion report is available to group scope staff only"],
            )
        engine: AsyncEngine = request.app.state.engine
        report = await get_ingestion_reports(engine)
        return JSONResponse(content=report.model_dump(mode="json"))

    @router.get("/refunds/{action_request_id}/provenance")
    async def refund_provenance(
        action_request_id: str, request: Request
    ) -> JSONResponse:
        """Return the full refund provenance chain for viewer or higher."""
        principal = await authenticate_request(request, StaffRole.VIEWER)
        engine: AsyncEngine = request.app.state.engine
        try:
            provenance = await get_refund_provenance(
                engine, action_request_id, principal.tenant_code
            )
        except NotFoundInScopeError:
            await record_staff_not_found_attempt(
                engine,
                username=principal.username,
                tenant_scope=principal.tenant_code,
                action="provenance_attempt_not_found",
                resource_id=action_request_id,
            )
            raise ApiError("not_found_in_scope", ["no refund in your scope"]) from None
        return JSONResponse(content=provenance)

    @router.get("/decisions/{decision_id}/audit")
    async def decision_audit(decision_id: str, request: Request) -> JSONResponse:
        """Return the full decision audit chain for viewer or higher."""
        principal = await authenticate_request(request, StaffRole.VIEWER)
        decision_pk = _parse_decision_pk(decision_id)
        engine: AsyncEngine = request.app.state.engine
        if decision_pk is None:
            await record_staff_not_found_attempt(
                engine,
                username=principal.username,
                tenant_scope=principal.tenant_code,
                action="decision_audit_attempt_not_found",
                resource_id=decision_id,
            )
            raise ApiError("not_found_in_scope", ["decision not in your scope"])
        try:
            audit = await get_decision_audit(engine, decision_pk, principal.tenant_code)
        except NotFoundInScopeError:
            await record_staff_not_found_attempt(
                engine,
                username=principal.username,
                tenant_scope=principal.tenant_code,
                action="decision_audit_attempt_not_found",
                resource_id=str(decision_pk),
            )
            raise ApiError(
                "not_found_in_scope", ["decision not in your scope"]
            ) from None
        return JSONResponse(content=audit)

    return router
