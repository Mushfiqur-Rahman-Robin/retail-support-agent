"""Server rendered staff pages (ED-04, FR-11, FR-24).

Templates and static assets live under frontend/ and are served with no
Node build step. Staff pages require a valid session and role; the demo page
is public.
"""

import hashlib
from pathlib import Path

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from starlette.responses import RedirectResponse, Response

from src.api.deps import authenticate_request
from src.api.errors import ApiError
from src.api.site_gate import (
    is_site_access_granted,
    safe_next_path,
)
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
from src.policies.service import list_policy_versions, list_tenant_codes
from src.staff.approvals import list_approval_queue

FRONTEND_ROOT: Path = Path(__file__).resolve().parents[2] / "frontend"
"""Repository relative frontend directory."""


def _compute_asset_version() -> str:
    """Fingerprint the static stylesheet and script to bust stale caches."""
    digest = hashlib.sha256()
    for name in ("style.css", "app.js"):
        asset = FRONTEND_ROOT / "static" / name
        if asset.is_file():
            digest.update(asset.read_bytes())
    return digest.hexdigest()[:10]


templates = Jinja2Templates(directory=str(FRONTEND_ROOT / "templates"))
templates.env.globals["asset_version"] = _compute_asset_version()  # pyright: ignore[reportArgumentType]


def _format_ms(value: float) -> str:
    """Format a latency value in milliseconds with one decimal place."""
    return f"{float(value):.1f}"


def _format_usd(value: float, places: int = 6) -> str:
    """Format a USD amount without scientific notation."""
    return f"{float(value):.{places}f}"


def format_display_revision(value: str) -> str:
    """Shorten the displayed UI revision to six characters."""
    text = str(value).strip()
    return text[:6] if len(text) > 6 else text


templates.env.filters["ms"] = _format_ms
templates.env.filters["usd"] = _format_usd
templates.env.filters["short_revision"] = format_display_revision


def build_page_routes() -> APIRouter:
    """Build the public and role gated HTML page routes."""
    router = APIRouter()

    @router.get("/", response_class=HTMLResponse)
    async def demo_page(request: Request) -> HTMLResponse:
        """Render the live AI agent chat page (U-17)."""
        settings = get_settings()
        return templates.TemplateResponse(
            request=request,
            name="index.html",
            context={
                "title": "AI Agent Chat",
                "revision": settings.app_revision,
                "active_page": "demo",
                "vision_ready": settings.is_vision_provider_ready,
                "voice_ready": settings.is_voice_provider_ready,
                "vision_max_image_bytes": settings.vision_max_image_bytes,
                "voice_max_audio_bytes": settings.voice_max_audio_bytes,
                "media_max_attachments": settings.media_max_attachments,
                "media_max_total_bytes": settings.media_max_total_bytes,
            },
        )

    @router.get("/access", response_class=HTMLResponse)
    async def access_page(request: Request) -> Response:
        """Render the shared interface sign-in gate or pass through when open."""
        settings = get_settings()
        next_path = safe_next_path(request.query_params.get("next", "/"))
        if not settings.site_access_enabled:
            return RedirectResponse(url="/", status_code=303)
        if is_site_access_granted(request, settings):
            return RedirectResponse(url=next_path, status_code=303)
        return templates.TemplateResponse(
            request=request,
            name="access.html",
            context={
                "title": "Interface access",
                "revision": settings.app_revision,
                "next_path": next_path,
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
        summary_payload = summary.model_dump(mode="json")
        if principal.tenant_code is None:
            page_alerts = list(summary_payload["total"]["alerts"])
            alert_scope = "total"
        else:
            page_alerts = [
                alert
                for brand_metrics in summary_payload["brands"].values()
                for alert in brand_metrics["alerts"]
            ]
            alert_scope = principal.tenant_code
        return templates.TemplateResponse(
            request=request,
            name="analytics.html",
            context={
                "title": "Analytics",
                "revision": get_settings().app_revision,
                "active_page": "analytics",
                "principal": principal,
                "window": window,
                "summary": summary_payload,
                "page_alerts": page_alerts,
                "alert_scope": alert_scope,
                "ingestion": (
                    None if ingestion is None else ingestion.model_dump(mode="json")
                ),
            },
        )

    @router.get("/policies", response_class=HTMLResponse)
    async def policies_page(request: Request) -> HTMLResponse:
        """Render versioned brand policies and the admin publish form."""
        try:
            principal = await authenticate_request(request, StaffRole.VIEWER)
        except ApiError as error:
            return _page_error(request, error.status_code, error.code, str(error))
        engine = request.app.state.engine
        all_tenants = await list_tenant_codes(engine)
        if principal.tenant_code is not None:
            visible_tenants = [
                tenant for tenant in all_tenants if tenant == principal.tenant_code
            ]
        else:
            visible_tenants = all_tenants
        families: list[dict[str, object]] = []
        for tenant in visible_tenants:
            versions = await list_policy_versions(engine, tenant)
            families.append(
                {
                    "tenant_code": tenant,
                    "versions": [
                        version.model_dump(mode="json") for version in versions
                    ],
                }
            )
        return templates.TemplateResponse(
            request=request,
            name="policies.html",
            context={
                "title": "Policy versions",
                "revision": get_settings().app_revision,
                "active_page": "policies",
                "principal": principal,
                "families": families,
                "can_publish": principal.role.value == "admin",
                "allowed_tenants": visible_tenants,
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
