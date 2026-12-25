"""Server rendered staff pages (ED-04, FR-11, FR-24).

Templates and static assets live under frontend/ and are served with no
Node build step. Staff pages require a valid session and role; the demo page
is public.
"""

from pathlib import Path

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates

from src.api.deps import authenticate_request
from src.api.errors import ApiError
from src.config import get_settings
from src.config.enums import StaffRole
from src.observability.analytics import (
    NotFoundInScopeError,
    get_analytics_summary,
    get_ingestion_reports,
    get_refund_provenance,
    parse_window,
    record_staff_not_found_attempt,
)
from src.staff.approvals import list_approval_queue

FRONTEND_ROOT: Path = Path(__file__).resolve().parents[2] / "frontend"
"""Repository relative frontend directory."""

templates = Jinja2Templates(directory=str(FRONTEND_ROOT / "templates"))


def build_page_routes() -> APIRouter:
    """Build the public and role gated HTML page routes."""
    router = APIRouter()

    @router.get("/", response_class=HTMLResponse)
    async def demo_page(request: Request) -> HTMLResponse:
        """Render the public demo chat page (U-17)."""
        return templates.TemplateResponse(
            request=request,
            name="index.html",
            context={
                "title": "Support inbox demo",
                "revision": get_settings().app_revision,
                "active_page": "demo",
            },
        )

    @router.get("/login", response_class=HTMLResponse)
    async def login_page(request: Request) -> HTMLResponse:
        """Render the staff login form."""
        return templates.TemplateResponse(
            request=request,
            name="login.html",
            context={
                "title": "Staff sign in",
                "revision": get_settings().app_revision,
                "active_page": "login",
            },
        )

    @router.get("/approvals", response_class=HTMLResponse)
    async def approvals_page(request: Request) -> HTMLResponse:
        """Render the pending refund approval queue for approver or admin."""
        try:
            principal = await authenticate_request(request, StaffRole.APPROVER)
        except ApiError as error:
            return _page_error(request, error.status_code, error.code, str(error))
        engine = request.app.state.engine
        items = await list_approval_queue(engine, principal, "pending")
        failed_items = await list_approval_queue(engine, principal, "failed")
        oldest_pending_age_seconds = max(
            (item.pending_age_seconds for item in items), default=0
        )
        pending_total_bdt = sum(item.amount_bdt for item in items)
        pending_age_warning = (
            oldest_pending_age_seconds
            > get_settings().alert_pending_approval_age_seconds
        )
        return templates.TemplateResponse(
            request=request,
            name="approvals.html",
            context={
                "title": "Pending approvals",
                "revision": get_settings().app_revision,
                "active_page": "approvals",
                "principal": principal,
                "items": items,
                "failed_items": failed_items,
                "oldest_pending_age_seconds": oldest_pending_age_seconds,
                "pending_total_bdt": pending_total_bdt,
                "pending_age_warning": pending_age_warning,
            },
        )

    @router.get(
        "/approvals/{action_request_id}/provenance", response_class=HTMLResponse
    )
    async def provenance_page(action_request_id: str, request: Request) -> HTMLResponse:
        """Render the human readable refund provenance chain for staff."""
        try:
            principal = await authenticate_request(request, StaffRole.VIEWER)
        except ApiError as error:
            return _page_error(request, error.status_code, error.code, str(error))
        engine = request.app.state.engine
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
            return _page_error(
                request, 404, "not_found_in_scope", "refund not in your scope"
            )
        return templates.TemplateResponse(
            request=request,
            name="provenance.html",
            context={
                "title": "Refund provenance",
                "revision": get_settings().app_revision,
                "active_page": "approvals",
                "principal": principal,
                "provenance": provenance,
            },
        )

    @router.get("/analytics", response_class=HTMLResponse)
    async def analytics_page(request: Request, window: str = "24h") -> HTMLResponse:
        """Render the per brand analytics page for viewer or higher."""
        try:
            principal = await authenticate_request(request, StaffRole.VIEWER)
        except ApiError as error:
            return _page_error(request, error.status_code, error.code, str(error))
        window = window.strip()
        try:
            parse_window(window)
        except (ValueError, OverflowError):
            window = "24h"
        engine = request.app.state.engine
        summary = await get_analytics_summary(
            engine,
            window=window,
            tenant_scope=principal.tenant_code,
            settings=get_settings(),
        )
        ingestion = (
            await get_ingestion_reports(engine)
            if principal.tenant_code is None
            else None
        )
        return templates.TemplateResponse(
            request=request,
            name="analytics.html",
            context={
                "title": "Analytics",
                "revision": get_settings().app_revision,
                "active_page": "analytics",
                "principal": principal,
                "window": window,
                "summary": summary.model_dump(mode="json"),
                "ingestion": (
                    None if ingestion is None else ingestion.model_dump(mode="json")
                ),
            },
        )

    return router


def _page_error(
    request: Request, status_code: int, code: str, _detail: str
) -> HTMLResponse:
    """Render a small role/session error page with the real status code."""
    return templates.TemplateResponse(
        request=request,
        name="error.html",
        context={
            "title": "Access unavailable",
            "status_code": status_code,
            "error_code": code,
            "detail": _detail,
            "revision": get_settings().app_revision,
            "active_page": "",
        },
        status_code=status_code,
    )
