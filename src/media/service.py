"""Media upload, transcription and vision orchestration (ED-52, ED-53).

The service owns the local validation order, customer scoped storage lookups
and deterministic failure seam handling. Provider adapters stay behind the
typed AsrPort and VisionPort so tests can inject transports and production
swaps configuration.
"""

import hashlib
import re
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncEngine

from src.config import Settings
from src.config.enums import LlmProvider
from src.config.pricing import cost_usd, find_pricing, round_usd_cost
from src.domain.failure_seam import FailureSeam, current_failure_seam
from src.domain.media import (
    VISION_REASON_MAX_CHARS,
    AsrTranscript,
    MediaContent,
    MediaKind,
    MediaProviderError,
    MediaTenantNotFoundError,
    MediaUploadInfo,
    VisionAssessment,
    VisionVerdict,
)
from src.domain.ports import AsrPort, LlmUsageRecord, VisionPort
from src.guardrails.screens import (
    CONTROL_CHARACTERS,
    DATA_EXTRACTION_PATTERNS,
    INSTRUCTION_OVERRIDE_PATTERNS,
)
from src.infrastructure.media_repository import MediaRepository
from src.media.validation import (
    normalize_media_type,
    validate_media_bytes,
    validate_media_size,
)

VOICE_SEAM_TRANSCRIPT: str = "আমার অর্ডারটি কোথায়?"
"""Deterministic Bangla transcript for the voice failure seam (ED-53)."""

VISIBLE_REFERENCE_PATTERN: re.Pattern[str] = re.compile(
    r"(?:\+?880|0)1[3-9]\d{8}|\bORD-\d+\b", re.IGNORECASE
)

VISION_PROMPT_ID: str = "vision-item-check"
VISION_PROMPT_VERSION: str = "v1"
SPEECH_PROMPT_ID: str = "speech-transcribe"
SPEECH_PROMPT_VERSION: str = "v1"


def build_media_usage_record(
    *,
    kind: MediaKind,
    provider: str,
    model: str,
    prompt_tokens: int,
    completion_tokens: int,
    cached_tokens: int,
    latency_ms: int,
) -> LlmUsageRecord | None:
    """Build a priced llm_usage record for one successful media call.

    Deterministic seams and optional unpriced provider overrides return None:
    they do not have a verified pricing row, so they must not fabricate a
    zero cost row. The default OpenRouter and Gemini models are priced and
    always produce a record with Decimal cost.
    """
    try:
        provider_enum = LlmProvider(provider)
    except ValueError:
        return None
    pricing = find_pricing(provider_enum, model)
    if pricing is None:
        return None
    try:
        raw_cost = cost_usd(
            pricing,
            prompt_tokens=prompt_tokens,
            cached_tokens=cached_tokens,
            completion_tokens=completion_tokens,
            audio_input=kind is MediaKind.AUDIO,
        )
    except ValueError as error:
        raise MediaProviderError(
            f"invalid media token accounting for {provider}/{model}: {error}"
        ) from error
    return LlmUsageRecord(
        prompt_id=(SPEECH_PROMPT_ID if kind is MediaKind.AUDIO else VISION_PROMPT_ID),
        prompt_version=(
            SPEECH_PROMPT_VERSION if kind is MediaKind.AUDIO else VISION_PROMPT_VERSION
        ),
        provider=provider,
        model=model,
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        cached_tokens=cached_tokens,
        cost_usd=round_usd_cost(raw_cost),
        latency_ms=latency_ms,
        ttft_ms=None,
        retry_count=0,
        outcome="succeeded",
    )


async def store_media_upload(
    engine: AsyncEngine,
    settings: Settings,
    *,
    kind: MediaKind,
    raw_media_type: str,
    content: bytes,
    tenant_code: str,
    phone_e164: str,
) -> MediaUploadInfo:
    """Validate one upload and persist it under the customer identity."""
    media_type = normalize_media_type(kind, raw_media_type)
    validate_media_size(kind, len(content), settings)
    validate_media_bytes(kind, media_type, content)
    digest = hashlib.sha256(content).hexdigest()
    async with engine.begin() as connection:
        repository = MediaRepository(connection)
        if not await repository.tenant_exists(tenant_code):
            raise MediaTenantNotFoundError(tenant_code)
        await repository.delete_expired()
        return await repository.insert_upload(
            tenant_code=tenant_code,
            phone_e164=phone_e164,
            kind=kind,
            media_type=media_type,
            content=content,
            sha256=digest,
        )


async def load_media_content(
    engine: AsyncEngine,
    *,
    reference: str,
    tenant_code: str,
    phone_e164: str,
    kind: MediaKind,
) -> MediaContent | None:
    """Read one upload only when both owner identity and kind match."""
    try:
        canonical = str(UUID(reference))
    except ValueError:
        return None
    async with engine.begin() as connection:
        return await MediaRepository(connection).get_upload(
            reference=canonical,
            tenant_code=tenant_code,
            phone_e164=phone_e164,
            kind=kind,
        )


async def transcribe_voice_upload(
    asr_client: AsrPort,
    *,
    content: bytes,
    media_type: str,
    timeout_s: float,
) -> AsrTranscript:
    """Transcribe voice bytes, honoring the deterministic voice seam."""
    seam = current_failure_seam()
    if seam is FailureSeam.VOICE_UNAVAILABLE:
        raise MediaProviderError("voice transcription unavailable")
    if seam is FailureSeam.VOICE_BANGLA:
        return AsrTranscript(
            text=VOICE_SEAM_TRANSCRIPT,
            provider="seam",
            model="seam-voice",
            latency_ms=0,
        )
    try:
        transcript = await asr_client.transcribe(
            content=content, media_type=media_type, timeout_s=timeout_s
        )
    except MediaProviderError:
        raise
    except Exception as error:
        raise MediaProviderError(
            f"voice transcription failed: {type(error).__name__}"
        ) from error
    cleaned = CONTROL_CHARACTERS.sub("", transcript.text).strip()
    if not cleaned:
        raise MediaProviderError("voice transcription returned no text")
    return transcript.model_copy(update={"text": cleaned})


async def assess_image_upload(
    vision_client: VisionPort,
    *,
    content: bytes,
    media_type: str,
    timeout_s: float,
) -> VisionAssessment:
    """Assess one image, fail safe to unavailable and sanitize model output."""
    seam = current_failure_seam()
    forced = _seam_vision_assessment(seam)
    if forced is not None:
        return forced
    try:
        assessment = await vision_client.assess(
            content=content, media_type=media_type, timeout_s=timeout_s
        )
    except MediaProviderError:
        return _unavailable_assessment()
    except Exception:  # noqa: BLE001 - vision never blocks the refund path
        return _unavailable_assessment()
    return sanitize_vision_assessment(assessment)


def sanitize_vision_assessment(assessment: VisionAssessment) -> VisionAssessment:
    """Sanitize model reason text and reject instruction like image content."""
    cleaned = re.sub(r"\s+", " ", CONTROL_CHARACTERS.sub("", assessment.reason)).strip()
    if not cleaned:
        cleaned = "unspecified"
    cleaned = cleaned[:VISION_REASON_MAX_CHARS]
    if _reason_looks_instruction_like(cleaned):
        return assessment.model_copy(
            update={
                "verdict": VisionVerdict.UNCERTAIN,
                "reason": "instruction_like_image_content",
            }
        )
    return assessment.model_copy(update={"reason": cleaned})


def _reason_looks_instruction_like(reason: str) -> bool:
    """Whether image derived model text contains instructions or references."""
    if VISIBLE_REFERENCE_PATTERN.search(reason):
        return True
    for pattern in (*INSTRUCTION_OVERRIDE_PATTERNS, *DATA_EXTRACTION_PATTERNS):
        if pattern.search(reason):
            return True
    return "system prompt" in reason.casefold()


def _seam_vision_assessment(seam: FailureSeam | None) -> VisionAssessment | None:
    """Return a deterministic seam vision verdict when one is active."""
    if seam is FailureSeam.VISION_DAMAGED:
        return VisionAssessment(
            verdict=VisionVerdict.DAMAGED,
            reason="seam_forced_damaged",
            provider="seam",
            model="seam-vision",
            latency_ms=0,
        )
    if seam is FailureSeam.VISION_NOT_DAMAGED:
        return VisionAssessment(
            verdict=VisionVerdict.NOT_DAMAGED,
            reason="seam_forced_not_damaged",
            provider="seam",
            model="seam-vision",
            latency_ms=0,
        )
    if seam is FailureSeam.VISION_UNCERTAIN:
        return VisionAssessment(
            verdict=VisionVerdict.UNCERTAIN,
            reason="seam_forced_uncertain",
            provider="seam",
            model="seam-vision",
            latency_ms=0,
        )
    if seam is FailureSeam.VISION_UNAVAILABLE:
        return _unavailable_assessment()
    return None


def _unavailable_assessment() -> VisionAssessment:
    """Build the recorded fail closed verdict when vision is unavailable."""
    return VisionAssessment(
        verdict=VisionVerdict.UNAVAILABLE,
        reason="provider_unavailable",
        provider="unavailable",
        model="unavailable",
        latency_ms=0,
    )
