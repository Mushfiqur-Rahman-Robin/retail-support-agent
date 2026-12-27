"""HTTP surface: webhook intake, health and version (ED-18, SPEC Sections 4.1 and 7).

The app factory acquires the engine, the Redis client and the LLM client from
the composition root in the lifespan and shares them through app.state, no
ingestion runs at startup (the compose app service owns it behind
SEED_INGEST_ON_START), and every rejection carries a stable error code.
Routes touch only the supervisor, the config and the typed schemas, never
infrastructure internals (ARCHITECTURE Section 4, ED-42).
"""

import asyncio
import hmac
import json
import re
import time
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import asynccontextmanager, suppress
from dataclasses import replace
from datetime import datetime
from uuid import uuid4

from fastapi import APIRouter, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import ValidationError
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine
from starlette.responses import Response

from src.agents.supervisor import (
    CollisionError,
    MissingOutcomeError,
    PipelineOutcome,
    UnknownTenantError,
    WebhookEnvelope,
    get_stored_event_media_state,
    process_delivery,
    record_media_collision,
)
from src.api.analytics_routes import build_analytics_routes
from src.api.cors import (
    CORS_ALLOW_HEADERS,
    CORS_ALLOW_METHODS,
    CORS_EXPOSE_HEADERS,
    CORS_PREFLIGHT_MAX_AGE_SECONDS,
    ConfiguredCorsOrigins,
)
from src.api.errors import (
    ApiError,
    api_error_handler,
    error_response,
    request_validation_error_handler,
)
from src.api.media_routes import build_media_routes
from src.api.page_routes import FRONTEND_ROOT, build_page_routes
from src.api.policy_routes import build_policy_routes
from src.api.schemas import WebhookEventIn, WebhookReplyAction, WebhookResponse
from src.api.site_gate import build_site_access_routes, site_access_redirect
from src.api.staff_routes import build_staff_routes
from src.cache import DedupMarker, SemanticCache, TokenBucketRateLimiter
from src.composition import ApplicationRuntime, build_runtime, close_runtime
from src.config import Settings, get_settings
from src.domain.errors import InvalidPhoneError
from src.domain.failure_seam import failure_seam_session, parse_failure_seam
from src.domain.language import detect_language
from src.domain.media import (
    MediaKind,
    MediaProviderError,
    VisionAttachment,
    VoiceAttachment,
)
from src.domain.message_types import classify_message_inputs
from src.domain.phone import normalize_bangladeshi_phone
from src.domain.ports import LlmUsageRecord
from src.domain.templates import render_template
from src.media.service import (
    assess_image_upload,
    build_media_usage_record,
    load_media_content,
    transcribe_voice_upload,
)
from src.observability import (
    SpanName,
    bind_request_context,
    clear_log_context,
    configure_logging,
    configure_tracing,
    get_logger,
    mask_phone,
    observe_span,
    set_span_attributes,
    shutdown_observability,
)
from src.staff import LoginRateLimiter, SessionRevocationStore
from src.staff.provisioning import sync_staff_users
from src.workers import run_recovery_sweep, worker_loop

logger = get_logger(__name__)

HEALTHY: str = "ok"
DEGRADED: str = "degraded"

CONTROL_CHARS_PATTERN: re.Pattern[str] = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
"""Control characters stripped from stored and processed message text (EC-M-10)."""

VOICE_TYPED_NOTE_PREFIX: str = "\nCustomer typed note: "
"""Separator joining a voice transcript and accompanying typed text (ED-62)."""


def _stored_voice_text_matches(stored_text: str, typed_text: str) -> bool:
    """Compare a voice redelivery's typed text with the stored combined text."""
    if VOICE_TYPED_NOTE_PREFIX in stored_text:
        _transcript, _separator, stored_typed = stored_text.partition(
            VOICE_TYPED_NOTE_PREFIX
        )
        return stored_typed == typed_text
    return typed_text == ""


def read_revision(settings: Settings) -> str:
    """Report the deployed revision for /health and /version (FR-22)."""
    return settings.app_revision


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
    """Acquire the process resources once through the composition root.

    The composition module owns engine, Redis, provider adapters and the LLM
    client wiring so this HTTP surface never imports provider details
    (ARCHITECTURE Section 4, ED-42). Everything closes on shutdown.
    """
    settings = get_settings()
    configure_logging(settings)
    configure_tracing(settings)
    runtime: ApplicationRuntime = build_runtime(settings)
    app.state.settings = settings
    app.state.runtime = runtime
    app.state.engine = runtime.engine
    app.state.redis = runtime.redis
    app.state.provider_client = runtime.provider_client
    app.state.llm_client = runtime.llm_client
    semantic_cache = SemanticCache(runtime.redis, settings, runtime.embeddings_adapter)
    app.state.semantic_cache = semantic_cache
    app.state.cache_invalidator = semantic_cache.invalidate_tenant
    app.state.dedup_marker = DedupMarker(runtime.redis)
    app.state.rate_limiter = TokenBucketRateLimiter(
        runtime.redis,
        settings.rate_limit_per_hour,
        settings.rate_limit_burst,
    )
    app.state.login_rate_limiter = LoginRateLimiter(runtime.redis)
    app.state.session_revocation = SessionRevocationStore(runtime.redis)
    app.state.payments_client = runtime.payments_client
    app.state.vision_client = runtime.vision_client
    app.state.asr_client = runtime.asr_client
    await sync_staff_users(runtime.engine, settings)
    worker_task: asyncio.Task[None] | None = None
    if settings.worker_enabled:
        await run_recovery_sweep(runtime.engine, settings)
        worker_task = asyncio.create_task(
            worker_loop(runtime.engine, settings, runtime.payments_client)
        )
        app.state.worker_task = worker_task
    try:
        yield
    finally:
        if worker_task is not None:
            worker_task.cancel()
            with suppress(asyncio.CancelledError):
                await worker_task
        await close_runtime(runtime)
        shutdown_observability()


def _apply_common_headers(response: Response, request_id: str | None) -> None:
    """Attach the baseline security headers and request id to a response."""
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    if request_id:
        response.headers["X-Request-ID"] = request_id


async def unhandled_error_handler(request: Request, error: Exception) -> JSONResponse:
    """Map unexpected errors to the stable internal_error envelope (SPEC 7)."""
    request_id = getattr(request.state, "request_id", None)
    logger.error(
        "api.unhandled_error",
        error_type=type(error).__name__,
        request_id=request_id or "no-request",
    )
    response = error_response("internal_error", ["unexpected internal error"])
    _apply_common_headers(response, request_id)
    return response


def create_app() -> FastAPI:
    """Build the FastAPI application (application factory pattern)."""
    application = FastAPI(
        title="Retail Support Agent", version="1.0.0", lifespan=lifespan
    )
    application.add_exception_handler(ApiError, api_error_handler)
    application.add_exception_handler(
        RequestValidationError, request_validation_error_handler
    )
    application.add_exception_handler(Exception, unhandled_error_handler)
    application.add_middleware(
        CORSMiddleware,
        allow_origins=ConfiguredCorsOrigins(),
        allow_credentials=True,
        allow_methods=list(CORS_ALLOW_METHODS),
        allow_headers=list(CORS_ALLOW_HEADERS),
        expose_headers=list(CORS_EXPOSE_HEADERS),
        max_age=CORS_PREFLIGHT_MAX_AGE_SECONDS,
    )
    application.include_router(_build_routes())
    application.include_router(build_site_access_routes())
    application.include_router(build_staff_routes())
    application.include_router(build_page_routes())
    application.include_router(build_policy_routes())
    application.include_router(build_analytics_routes())
    application.include_router(build_media_routes())
    static_directory = FRONTEND_ROOT / "static"
    if static_directory.is_dir():
        application.mount(
            "/static", StaticFiles(directory=str(static_directory)), name="static"
        )

    @application.middleware("http")
    async def request_middleware(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        """Bind request id context, log the request and set security headers."""
        started_ns = time.perf_counter_ns()
        request_id = uuid4().hex
        request.state.request_id = request_id
        bind_request_context(request_id=request_id)
        try:
            gate_response = site_access_redirect(request, get_settings())
            response: Response
            if gate_response is not None:
                response = gate_response
            else:
                try:
                    response = await call_next(request)
                except Exception:
                    logger.error(
                        "http.request.failed",
                        method=request.method,
                        path=request.url.path,
                        duration_ms=int(
                            (time.perf_counter_ns() - started_ns) / 1_000_000
                        ),
                        request_id=request_id,
                    )
                    raise
            logger.info(
                "http.request.completed",
                method=request.method,
                path=request.url.path,
                status_code=response.status_code,
                duration_ms=int((time.perf_counter_ns() - started_ns) / 1_000_000),
                request_id=request_id,
            )
            _apply_common_headers(response, request_id)
            if request.url.path in {
                "/",
                "/access",
                "/login",
                "/approvals",
                "/analytics",
                "/policies",
            } or request.url.path.startswith("/approvals/"):
                response.headers["Cache-Control"] = "no-store"
            return response
        finally:
            clear_log_context()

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
    provided = request.headers.get("x-webhook-token", "")
    if not hmac.compare_digest(provided, expected):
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
    text_content = CONTROL_CHARS_PATTERN.sub("", event.text).strip()
    attachment_count = int(event.voice_ref is not None) + int(
        event.image_ref is not None
    )
    if attachment_count > settings.media_max_attachments:
        raise ApiError(
            "validation_failed",
            [
                "at most "
                f"{settings.media_max_attachments} media attachments are allowed "
                "per message"
            ],
        )
    if not text_content and event.voice_ref is None and event.image_ref is None:
        raise ApiError(
            "validation_failed",
            ["text, voice_ref or image_ref is required"],
        )
    if len(text_content) > settings.webhook_text_max_chars:
        raise ApiError(
            "validation_failed",
            [
                "text must be 1 to "
                f"{settings.webhook_text_max_chars} characters after trimming"
            ],
        )
    message_type, message_kinds = classify_message_inputs(
        has_text=bool(text_content),
        has_image=event.image_ref is not None,
        has_voice=event.voice_ref is not None,
    )
    return WebhookEnvelope(
        event_id=event.event_id,
        tenant_code=tenant_code,
        phone_e164=phone_e164,
        seq=event.seq,
        sent_at=sent_at,
        text_content=text_content,
        voice_ref=event.voice_ref,
        image_ref=event.image_ref,
        message_type=message_type,
        message_kinds=message_kinds,
    )


async def _resolve_media(
    request: Request, settings: Settings, envelope: WebhookEnvelope
) -> WebhookEnvelope:
    """Replay exact media redeliveries and resolve new media before pipeline."""
    engine: AsyncEngine = request.app.state.engine
    stored, stored_voice, stored_image = await get_stored_event_media_state(
        engine, envelope.tenant_code, envelope.event_id
    )
    if stored is not None:
        same_media = (
            envelope.voice_ref == stored_voice and envelope.image_ref == stored_image
        )
        if stored_voice is not None:
            same_text = _stored_voice_text_matches(
                stored.text_content, envelope.text_content
            )
        else:
            same_text = envelope.text_content == stored.text_content
        same_envelope = (
            stored.from_phone_e164 == envelope.phone_e164
            and stored.seq == envelope.seq
            and stored.sent_at == envelope.sent_at
        )
        if not (same_media and same_text and same_envelope):
            await record_media_collision(engine, stored, envelope)
        return replace(
            envelope,
            text_content=stored.text_content,
            voice_ref=None,
            image_ref=None,
        )
    voice_upload = None
    image_upload = None
    media_usage: list[LlmUsageRecord] = []
    if envelope.voice_ref is not None:
        voice_upload = await load_media_content(
            engine,
            reference=envelope.voice_ref,
            tenant_code=envelope.tenant_code,
            phone_e164=envelope.phone_e164,
            kind=MediaKind.AUDIO,
        )
        if voice_upload is None:
            raise ApiError(
                "not_found_in_scope",
                ["voice reference not found for this customer"],
            )
    if envelope.image_ref is not None:
        image_upload = await load_media_content(
            engine,
            reference=envelope.image_ref,
            tenant_code=envelope.tenant_code,
            phone_e164=envelope.phone_e164,
            kind=MediaKind.IMAGE,
        )
        if image_upload is None:
            raise ApiError(
                "not_found_in_scope",
                ["image reference not found for this customer"],
            )
    total_bytes = sum(
        len(upload.content)
        for upload in (voice_upload, image_upload)
        if upload is not None
    )
    if total_bytes > settings.media_max_total_bytes:
        raise ApiError(
            "payload_too_large",
            [
                "combined media exceeds "
                f"{settings.media_max_total_bytes} bytes for one message"
            ],
        )
    if voice_upload is not None:
        try:
            transcript = await transcribe_voice_upload(
                request.app.state.asr_client,
                content=voice_upload.content,
                media_type=voice_upload.media_type,
                timeout_s=settings.deep_llm_timeout_s,
            )
        except MediaProviderError:
            raise ApiError(
                "provider_error", ["voice transcription unavailable"]
            ) from None
        transcript_text = CONTROL_CHARS_PATTERN.sub("", transcript.text).strip()
        if (
            not transcript_text
            or len(transcript_text) > settings.webhook_text_max_chars
        ):
            raise ApiError(
                "validation_failed",
                [
                    "transcribed voice text must be 1 to "
                    f"{settings.webhook_text_max_chars} characters"
                ],
            )
        typed_text = envelope.text_content
        combined_text = (
            f"{transcript_text}{VOICE_TYPED_NOTE_PREFIX}{typed_text}"
            if typed_text
            else transcript_text
        )
        if len(combined_text) > settings.webhook_text_max_chars:
            raise ApiError(
                "validation_failed",
                [
                    "combined typed and transcribed text must be at most "
                    f"{settings.webhook_text_max_chars} characters"
                ],
            )
        voice_usage = build_media_usage_record(
            kind=MediaKind.AUDIO,
            provider=transcript.provider,
            model=transcript.model,
            prompt_tokens=transcript.prompt_tokens,
            completion_tokens=transcript.completion_tokens,
            cached_tokens=transcript.cached_tokens,
            latency_ms=transcript.latency_ms,
        )
        if voice_usage is not None:
            media_usage.append(voice_usage)
        envelope = replace(
            envelope,
            text_content=combined_text,
            voice_ref=None,
            voice=VoiceAttachment(
                reference=voice_upload.reference,
                media_type=voice_upload.media_type,
                provider=transcript.provider,
                model=transcript.model,
                latency_ms=transcript.latency_ms,
                characters=len(transcript_text),
            ),
        )
    if image_upload is not None:
        assessment = await assess_image_upload(
            request.app.state.vision_client,
            content=image_upload.content,
            media_type=image_upload.media_type,
            timeout_s=settings.fast_llm_timeout_s,
        )
        image_usage = build_media_usage_record(
            kind=MediaKind.IMAGE,
            provider=assessment.provider,
            model=assessment.model,
            prompt_tokens=assessment.prompt_tokens,
            completion_tokens=assessment.completion_tokens,
            cached_tokens=assessment.cached_tokens,
            latency_ms=assessment.latency_ms,
        )
        if image_usage is not None:
            media_usage.append(image_usage)
        envelope = replace(
            envelope,
            image_ref=None,
            image=VisionAttachment(
                reference=image_upload.reference,
                media_type=image_upload.media_type,
                verdict=assessment.verdict,
                reason=assessment.reason,
                provider=assessment.provider,
                model=assessment.model,
                latency_ms=assessment.latency_ms,
            ),
        )
    return replace(envelope, media_usage=tuple(media_usage))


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
        actions=[
            WebhookReplyAction.model_validate(action) for action in outcome.actions
        ],
        policy_version=outcome.policy_version,
        decision_id=outcome.decision_id,
    )


async def apply_rate_limit(
    request: Request, tenant_code: str, phone_e164: str, text_content: str
) -> None:
    """Enforce the per phone token bucket at intake (ED-33, EC-S-03).

    A denied delivery raises the stable 429 rate_limited error with a polite
    templated note in the heuristic customer language.
    """
    limiter: TokenBucketRateLimiter = request.app.state.rate_limiter
    decision = await limiter.check(f"{tenant_code}:{phone_e164}")
    if decision.allowed:
        return
    settings: Settings = get_settings()
    detection = detect_language(text_content, settings.effective_banglish_lexicon)
    note = render_template("rate-limited", detection.language)
    raise ApiError("rate_limited", [note])


async def webhook(request: Request) -> JSONResponse:
    """Ingest one event and return the outcome (FR-01).

    Accepts application/json and text/plain (a pasted raw event line). The
    optional shared token header is X-Webhook-Token (EC-M-16). Money never
    waits on this response (AC-01.4): the refund pipeline is worker owned.
    """
    with observe_span(SpanName.WEBHOOK_RECEIVE):
        _require_shared_token(request, get_settings())
        event = await _parse_webhook_body(request)
        envelope = _normalize_envelope(event)
        bind_request_context(
            tenant=envelope.tenant_code,
            phone_masked=mask_phone(envelope.phone_e164),
        )
        set_span_attributes(
            tenant=envelope.tenant_code,
            phone_masked=mask_phone(envelope.phone_e164),
        )
        engine: AsyncEngine = request.app.state.engine
        settings: Settings = get_settings()
        await apply_rate_limit(
            request, envelope.tenant_code, envelope.phone_e164, envelope.text_content
        )
        llm_client = request.app.state.llm_client
        dedup_marker: DedupMarker = request.app.state.dedup_marker
        semantic_cache = request.app.state.semantic_cache
        seam_header = (
            request.headers.get("x-eval-seam")
            if settings.failure_seam_enabled
            else None
        )
        try:
            seam = parse_failure_seam(seam_header)
        except ValueError as error:
            raise ApiError("validation_failed", [str(error)]) from None
        try:
            with failure_seam_session(seam):
                envelope = await _resolve_media(request, settings, envelope)
                outcome = await process_delivery(
                    engine,
                    settings,
                    envelope,
                    llm_client,
                    dedup_marker,
                    semantic_cache,
                )
        except UnknownTenantError:
            raise ApiError(
                "unknown_tenant", [f"tenant {envelope.tenant_code} is not known"]
            ) from None
        except CollisionError:
            raise ApiError(
                "duplicate_collision",
                [
                    f"event {envelope.event_id} was already delivered with "
                    "different content"
                ],
            ) from None
        except MissingOutcomeError:
            raise ApiError(
                "internal_error",
                [
                    f"stored event {envelope.event_id} has no committed outcome to replay"
                ],
            ) from None
        response = _response_for(envelope, outcome)
        set_span_attributes(
            event_id=envelope.event_id,
            status=outcome.status,
            duplicate=outcome.duplicate,
            language=outcome.language,
        )
        with observe_span(SpanName.REPLY_SEND):
            logger.info(
                "webhook.processed",
                event_id=envelope.event_id,
                status=outcome.status,
                duplicate=outcome.duplicate,
                language=outcome.language,
                decision_id=outcome.decision_id,
                action_count=len(response.actions),
            )
            return JSONResponse(
                status_code=200, content=response.model_dump(mode="json")
            )


app = create_app()
