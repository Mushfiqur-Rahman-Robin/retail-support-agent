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
from src.observability.analytics import get_analytics_summary, get_ingestion_reports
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
                "title": "Retail Support Agent",
                "revision": get_settings().app_revision,
            },
        )

    @router.get("/login", response_class=HTMLResponse)
    async def login_page(request: Request) -> HTMLResponse:
        """Render the staff login form."""
        return templates.TemplateResponse(
            request=request,
            name="login.html",
            context={"title": "Staff login", "revision": get_settings().app_revision},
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
        return templates.TemplateResponse(
            request=request,
            name="approvals.html",
            context={
                "title": "Pending approvals",
                "revision": get_settings().app_revision,
                "principal": principal,
                "items": items,
                "failed_items": failed_items,
            },
        )

    @router.get("/analytics", response_class=HTMLResponse)
    async def analytics_page(request: Request) -> HTMLResponse:
        """Render the per brand analytics page for viewer or higher."""
        try:
            principal = await authenticate_request(request, StaffRole.VIEWER)
        except ApiError as error:
            return _page_error(request, error.status_code, error.code, str(error))
        engine = request.app.state.engine
        summary = await get_analytics_summary(
            engine,
            window="24h",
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
                "principal": principal,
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
            "title": "Access denied",
            "status_code": status_code,
            "error_code": code,
            "revision": get_settings().app_revision,
        },
        status_code=status_code,
    )
