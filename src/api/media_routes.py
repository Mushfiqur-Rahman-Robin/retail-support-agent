"""Customer media upload routes for vision and voice bonuses (ED-52, ED-53).

Raw bytes are posted with the customer identity headers X-Tenant-Code and
X-Customer-Phone and the media Content-Type. The response is an unguessable
upload reference that a webhook envelope can carry as image_ref or voice_ref.
Size, media type and magic byte limits are enforced before storage.
"""

import hmac

from fastapi import APIRouter, Header, Request
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncEngine

from src.api.errors import ApiError
from src.config import Settings, get_settings
from src.domain.errors import InvalidPhoneError
from src.domain.media import (
    MediaKind,
    MediaTenantNotFoundError,
    MediaValidationError,
)
from src.domain.phone import normalize_bangladeshi_phone
from src.media.service import store_media_upload


def build_media_routes() -> APIRouter:
    """Build the customer media upload routes."""
    router = APIRouter(prefix="/api/v1/media")

    @router.post("/images")
    async def upload_image(
        request: Request,
        x_tenant_code: str = Header(..., alias="X-Tenant-Code"),
        x_customer_phone: str = Header(..., alias="X-Customer-Phone"),
    ) -> JSONResponse:
        """Store one validated damage photo and return its reference."""
        return await _store_upload(
            request,
            kind=MediaKind.IMAGE,
            tenant_raw=x_tenant_code,
            phone_raw=x_customer_phone,
        )

    @router.post("/audio")
    async def upload_audio(
        request: Request,
        x_tenant_code: str = Header(..., alias="X-Tenant-Code"),
        x_customer_phone: str = Header(..., alias="X-Customer-Phone"),
    ) -> JSONResponse:
        """Store one validated voice recording and return its reference."""
        return await _store_upload(
            request,
            kind=MediaKind.AUDIO,
            tenant_raw=x_tenant_code,
            phone_raw=x_customer_phone,
        )

    return router


async def _store_upload(
    request: Request,
    *,
    kind: MediaKind,
    tenant_raw: str,
    phone_raw: str,
) -> JSONResponse:
    """Validate the upload headers, body and identity before persisting."""
    settings: Settings = get_settings()
    expected_token = settings.webhook_shared_token.get_secret_value()
    if expected_token:
        provided = request.headers.get("x-webhook-token", "")
        if not hmac.compare_digest(provided, expected_token):
            raise ApiError("unauthorized")
    tenant_code = tenant_raw.strip().lower()
    if not tenant_code:
        raise ApiError("validation_failed", ["X-Tenant-Code must not be empty"])
    try:
        phone_e164 = normalize_bangladeshi_phone(phone_raw)
    except InvalidPhoneError:
        raise ApiError(
            "bad_phone", ["X-Customer-Phone is not a valid Bangladeshi number"]
        ) from None
    limit = (
        settings.vision_max_image_bytes
        if kind is MediaKind.IMAGE
        else settings.voice_max_audio_bytes
    )
    limiter = request.app.state.rate_limiter
    decision = await limiter.check(f"{tenant_code}:{phone_e164}:media")
    if not decision.allowed:
        raise ApiError("rate_limited", ["too many media uploads"])
    content = await _read_limited_body(request, limit)
    engine: AsyncEngine = request.app.state.engine
    try:
        info = await store_media_upload(
            engine,
            settings,
            kind=kind,
            raw_media_type=request.headers.get("content-type", ""),
            content=content,
            tenant_code=tenant_code,
            phone_e164=phone_e164,
        )
    except MediaTenantNotFoundError:
        raise ApiError("unknown_tenant", [f"unknown tenant {tenant_code}"]) from None
    except MediaValidationError as error:
        raise ApiError("validation_failed", [error.message]) from None
    return JSONResponse(content=info.model_dump(mode="json"))


async def _read_limited_body(request: Request, limit: int) -> bytes:
    """Stream the request body and stop as soon as the size cap is crossed."""
    declared = request.headers.get("content-length")
    if declared is not None:
        try:
            if int(declared) > limit:
                raise ApiError("payload_too_large", [f"upload exceeds {limit} bytes"])
        except ValueError:
            raise ApiError(
                "validation_failed", ["invalid Content-Length header"]
            ) from None
    chunks: list[bytes] = []
    total = 0
    async for chunk in request.stream():
        total += len(chunk)
        if total > limit:
            raise ApiError("payload_too_large", [f"upload exceeds {limit} bytes"])
        chunks.append(chunk)
    return b"".join(chunks)
