"""HTTP surface: webhook intake, health and version (ED-18, SPEC Sections 4.1 and 7).

The app factory is the composition root: the engine and the Redis client are
acquired once in the lifespan and shared through app.state, no ingestion runs
at startup (the compose app service owns it behind SEED_INGEST_ON_START), and
every rejection carries a stable error code. Routes touch only the
supervisor, the config and the typed schemas, never infrastructure internals
(ARCHITECTURE Section 4).
"""

import json
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from datetime import datetime

import httpx
from fastapi import APIRouter, FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import ValidationError
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from src.agents.supervisor import (
    CollisionError,
    MissingOutcomeError,
    PipelineOutcome,
    UnknownTenantError,
    WebhookEnvelope,
    process_delivery,
)
from src.api.errors import ApiError, api_error_handler
from src.api.schemas import WebhookEventIn, WebhookResponse
from src.config import Settings, get_settings
from src.domain.errors import InvalidPhoneError
from src.domain.phone import normalize_bangladeshi_phone
from src.infrastructure.database import build_engine
from src.infrastructure.redis_client import build_redis_client
from src.infrastructure.usage_repository import UsageRepository
from src.llm.client import LlmClient
from src.llm.gemini_adapter import GeminiAdapter
from src.llm.openrouter_adapter import OpenRouterAdapter

HEALTHY: str = "ok"
DEGRADED: str = "degraded"


def read_revision(settings: Settings) -> str:
    """Report the deployed revision for /health and /version (FR-22)."""
    return settings.app_revision


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
    """Acquire the engine, the Redis client and the LLM chain once (composition root).

    The adapters are wired here so provider details never leave src/llm
    (ARCHITECTURE Section 4). The httpx clients close on shutdown.
    """
    settings = get_settings()
    app.state.settings = settings
    app.state.engine = build_engine(settings)
    app.state.redis = None
    if settings.redis_url:
        app.state.redis = build_redis_client(settings)
    provider_client = httpx.AsyncClient()
    app.state.provider_client = provider_client
    openrouter = OpenRouterAdapter(settings, provider_client)
    gemini = GeminiAdapter(settings, provider_client)
    app.state.llm_client = LlmClient(
        openrouter, gemini, settings, UsageRepository(app.state.engine)
    )
    try:
        yield
    finally:
        await app.state.engine.dispose()
        if app.state.redis is not None:
            await app.state.redis.aclose()
        await provider_client.aclose()


def create_app() -> FastAPI:
    """Build the FastAPI application (application factory pattern)."""
    application = FastAPI(
        title="Retail Support Agent", version="1.0.0", lifespan=lifespan
    )
    application.add_exception_handler(ApiError, api_error_handler)
    application.include_router(_build_routes())
    return application


def _build_routes() -> APIRouter:
    router = APIRouter()
    router.add_api_route("/health", health, methods=["GET"], response_model=None)
    router.add_api_route("/version", version, methods=["GET"])
    router.add_api_route("/webhook", webhook, methods=["POST"], response_model=None)
    return router


async def health(request: Request) -> JSONResponse:
    """Liveness plus dependency checks and the revision (SPEC Section 7)."""
    settings: Settings = get_settings()
    engine: AsyncEngine = request.app.state.engine
    redis_client = request.app.state.redis
    dependencies: dict[str, str] = {}
    overall = HEALTHY
    try:
        async with engine.connect() as connection:
            await connection.execute(text("SELECT 1"))
        dependencies["database"] = HEALTHY
    except Exception:  # noqa: BLE001 - health reports, never crashes
        dependencies["database"] = "unreachable"
        overall = DEGRADED
    if redis_client is not None:
        try:
            await redis_client.ping()
            dependencies["redis"] = HEALTHY
        except Exception:  # noqa: BLE001 - health reports, never crashes
            dependencies["redis"] = "unreachable"
            overall = DEGRADED
    return JSONResponse(
        status_code=200 if overall == HEALTHY else 503,
        content={
            "status": overall,
            "revision": read_revision(settings),
            "dependencies": dependencies,
        },
    )


async def version() -> dict[str, str]:
    """Report the build revision (FR-22)."""
    return {"revision": read_revision(get_settings())}


async def _parse_webhook_body(request: Request) -> WebhookEventIn:
    """Parse the JSON or raw text body into the envelope (AC-01.3).

    A text/plain body is a pasted raw event line and parses identically to
    the JSON body. Extra fields are tolerated (SPEC Section 4.1).
    """
    content_type = (request.headers.get("content-type") or "").split(";")[0].strip()
    body = await request.body()
    settings: Settings = get_settings()
    if len(body) > settings.webhook_max_body_bytes:
        raise ApiError("payload_too_large")
    if content_type not in {"application/json", "text/plain", ""}:
        raise ApiError(
            "validation_failed", [f"unsupported content type: {content_type}"]
        )
    try:
        payload = json.loads(body.decode("utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise ApiError(
            "validation_failed", ["body is not a JSON event object"]
        ) from None
    if not isinstance(payload, dict):
        raise ApiError("validation_failed", ["body must be a JSON event object"])
    try:
        return WebhookEventIn.model_validate(payload)
    except ValidationError as error:
        raise ApiError(
            "validation_failed",
            [
                f"field {'.'.join(str(part) for part in item['loc'])}: {item['msg']}"
                for item in error.errors()
            ],
        ) from None


def _require_shared_token(request: Request, settings: Settings) -> None:
    """Enforce the optional shared token header X-Webhook-Token (EC-M-16)."""
    expected = settings.webhook_shared_token.get_secret_value()
    if not expected:
        return
    if request.headers.get("x-webhook-token", "") != expected:
        raise ApiError("unauthorized")


def _normalize_envelope(event: WebhookEventIn) -> WebhookEnvelope:
    """Normalize the parsed envelope for the pipeline (FR-04)."""
    tenant_code = event.tenant.strip().lower()
    if not tenant_code:
        raise ApiError("unknown_tenant", ["tenant is empty"])
    try:
        phone_e164 = normalize_bangladeshi_phone(event.from_)
    except InvalidPhoneError:
        raise ApiError(
            "bad_phone", ["from is not a valid Bangladeshi mobile number"]
        ) from None
    try:
        sent_at = datetime.fromisoformat(event.sent_at)
    except ValueError:
        raise ApiError(
            "validation_failed", ["sent_at is not an ISO 8601 timestamp"]
        ) from None
    if sent_at.tzinfo is None:
        raise ApiError("validation_failed", ["sent_at must carry a UTC offset"])
    settings: Settings = get_settings()
    text_content = event.text.strip()
    if not text_content or len(text_content) > settings.webhook_text_max_chars:
        raise ApiError(
            "validation_failed",
            [
                "text must be 1 to "
                f"{settings.webhook_text_max_chars} characters after trimming"
            ],
        )
    return WebhookEnvelope(
        event_id=event.event_id,
        tenant_code=tenant_code,
        phone_e164=phone_e164,
        seq=event.seq,
        sent_at=sent_at,
        text_content=text_content,
    )


def _response_for(
    envelope: WebhookEnvelope, outcome: PipelineOutcome
) -> WebhookResponse:
    """Shape the pipeline outcome into the SPEC 4.1 response."""
    return WebhookResponse(
        event_id=envelope.event_id,
        status=outcome.status,
        duplicate=outcome.duplicate,
        language=outcome.language,
        reply=outcome.reply,
        actions=[],
        policy_version=None,
        decision_id=outcome.decision_id,
    )


def check_rate_limit(phone_e164: str, settings: Settings) -> None:
    """Rate limit hook point at intake (ED-33).

    The per phone token bucket in Redis lands with t-v1-cache-limits; until
    then this hook passes every delivery through. It exists so the intake
    path never needs restructuring when the limiter arrives, and 429 with
    the rate_limited code is raised here.
    """
    _ = phone_e164, settings


async def webhook(request: Request) -> JSONResponse:
    """Ingest one event and return the outcome (FR-01).

    Accepts application/json and text/plain (a pasted raw event line). The
    optional shared token header is X-Webhook-Token (EC-M-16). Money never
    waits on this response (AC-01.4): the refund pipeline is worker owned.
    """
    _require_shared_token(request, get_settings())
    event = await _parse_webhook_body(request)
    envelope = _normalize_envelope(event)
    check_rate_limit(envelope.phone_e164, get_settings())
    engine: AsyncEngine = request.app.state.engine
    settings: Settings = get_settings()
    llm_client = request.app.state.llm_client
    try:
        outcome = await process_delivery(engine, settings, envelope, llm_client)
    except UnknownTenantError:
        raise ApiError(
            "unknown_tenant", [f"tenant {envelope.tenant_code} is not known"]
        ) from None
    except CollisionError:
        raise ApiError(
            "duplicate_collision",
            [f"event {envelope.event_id} was already delivered with different content"],
        ) from None
    except MissingOutcomeError:
        raise ApiError(
            "internal_error",
            [f"stored event {envelope.event_id} has no committed outcome to replay"],
        ) from None
    response = _response_for(envelope, outcome)
    return JSONResponse(status_code=200, content=response.model_dump(mode="json"))
