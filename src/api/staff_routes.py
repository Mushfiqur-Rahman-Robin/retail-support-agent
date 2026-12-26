"""Staff session and approvals API routes (SPEC Section 7, FR-11, FR-26)."""

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncEngine

from src.api.deps import (
    authenticate_request,
    client_key,
    login_rate_limiter,
    session_revocation_store,
)
from src.api.errors import ApiError
from src.api.schemas import ApprovalNoteIn, StaffLoginIn
from src.config import get_settings
from src.config.enums import Environment, StaffRole
from src.staff.approvals import (
    ApprovalNotFoundError,
    PhotoVerificationRequiredError,
    StaleDecisionError,
    decide_refund,
    list_approval_queue,
    requeue_refund,
)
from src.staff.auth import (
    SESSION_COOKIE_NAME,
    SESSION_COOKIE_PATH,
    StaffAuthenticationError,
)
from src.staff.login import LoginRateLimitedError, login_staff, logout_staff


def build_staff_routes() -> APIRouter:
    """Build the /api/v1 staff and approvals routes."""
    router = APIRouter(prefix="/api/v1")

    @router.post("/staff/session")
    async def create_session(payload: StaffLoginIn, request: Request) -> JSONResponse:
        """Login, issue a bearer token and set the HttpOnly session cookie."""
        settings = get_settings()
        engine: AsyncEngine = request.app.state.engine
        try:
            result = await login_staff(
                engine,
                settings,
                login_rate_limiter(request),
                username=payload.username,
                password=payload.password,
                client_key=client_key(request),
            )
        except LoginRateLimitedError:
            raise ApiError("rate_limited", ["too many login attempts"]) from None
        except StaffAuthenticationError:
            raise ApiError("unauthorized", ["invalid username or password"]) from None
        response = JSONResponse(
            content={
                "token": result.token,
                "username": result.principal.username,
                "role": result.principal.role.value,
                "tenant_code": result.principal.tenant_code,
                "expires_at": result.principal.expires_at,
            }
        )
        response.set_cookie(
            key=SESSION_COOKIE_NAME,
            value=result.token,
            httponly=True,
            samesite="lax",
            secure=settings.environment is Environment.PRODUCTION,
            max_age=settings.staff_session_ttl_minutes * 60,
            path=SESSION_COOKIE_PATH,
        )
        return response

    @router.delete("/staff/session")
    async def delete_session(request: Request) -> JSONResponse:
        """Logout: revoke the session id, clear the cookie and audit."""
        principal = await authenticate_request(request)
        settings = get_settings()
        engine: AsyncEngine = request.app.state.engine
        await logout_staff(engine, session_revocation_store(request), principal)
        response = JSONResponse(content={"status": "logged_out"})
        response.delete_cookie(
            key=SESSION_COOKIE_NAME,
            path=SESSION_COOKIE_PATH,
            secure=settings.environment is Environment.PRODUCTION,
        )
        return response

    @router.get("/approvals")
    async def get_approvals(
        request: Request, status: str | None = None
    ) -> JSONResponse:
        """List the approval queue visible to approver and admin roles."""
        principal = await authenticate_request(request, StaffRole.APPROVER)
        engine: AsyncEngine = request.app.state.engine
        try:
            items = await list_approval_queue(engine, principal, status)
        except ValueError as error:
            raise ApiError("validation_failed", [str(error)]) from None
        return JSONResponse(
            content={
                "items": [item.model_dump(mode="json") for item in items],
                "count": len(items),
            }
        )

    @router.post("/approvals/{action_request_id}/approve")
    async def approve_request(
        action_request_id: str,
        request: Request,
        payload: ApprovalNoteIn | None = None,
    ) -> JSONResponse:
        """Approve one pending refund and enqueue the provider pipeline."""
        principal = await authenticate_request(request, StaffRole.APPROVER)
        engine: AsyncEngine = request.app.state.engine
        note = "" if payload is None else payload.note
        try:
            result = await decide_refund(
                engine,
                principal,
                action_request_id,
                decision="approved",
                note=note,
            )
        except ApprovalNotFoundError:
            raise ApiError(
                "not_found_in_scope", ["no pending approval in your scope"]
            ) from None
        except StaleDecisionError as error:
            raise ApiError(
                "conflict_stale",
                [error.reason, f"current_status={error.current_status}"],
            ) from None
        except PhotoVerificationRequiredError as error:
            raise ApiError(
                "conflict_photo_required",
                [error.reason, f"current_status={error.current_status}"],
            ) from None
        return JSONResponse(content=result.model_dump(mode="json"))

    @router.post("/approvals/{action_request_id}/reject")
    async def reject_request(
        action_request_id: str,
        request: Request,
        payload: ApprovalNoteIn | None = None,
    ) -> JSONResponse:
        """Reject one pending refund with an optional note."""
        principal = await authenticate_request(request, StaffRole.APPROVER)
        engine: AsyncEngine = request.app.state.engine
        note = "" if payload is None else payload.note
        try:
            result = await decide_refund(
                engine,
                principal,
                action_request_id,
                decision="rejected",
                note=note,
            )
        except ApprovalNotFoundError:
            raise ApiError(
                "not_found_in_scope", ["no pending approval in your scope"]
            ) from None
        except StaleDecisionError as error:
            raise ApiError(
                "conflict_stale",
                [error.reason, f"current_status={error.current_status}"],
            ) from None
        except PhotoVerificationRequiredError as error:
            raise ApiError(
                "conflict_photo_required",
                [error.reason, f"current_status={error.current_status}"],
            ) from None
        return JSONResponse(content=result.model_dump(mode="json"))

    @router.post("/approvals/{action_request_id}/requeue")
    async def requeue_request(
        action_request_id: str,
        request: Request,
        payload: ApprovalNoteIn | None = None,
    ) -> JSONResponse:
        """Requeue one failed refund with the same request and key."""
        principal = await authenticate_request(request, StaffRole.APPROVER)
        engine: AsyncEngine = request.app.state.engine
        note = "" if payload is None else payload.note
        try:
            result = await requeue_refund(
                engine, principal, action_request_id, note=note
            )
        except ApprovalNotFoundError:
            raise ApiError("not_found_in_scope", ["no refund in your scope"]) from None
        except StaleDecisionError as error:
            raise ApiError(
                "conflict_stale",
                [error.reason, f"current_status={error.current_status}"],
            ) from None
        return JSONResponse(content=result.model_dump(mode="json"))

    return router
