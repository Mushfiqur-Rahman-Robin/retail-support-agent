"""Media upload, voice transcription and vision check types (ED-52, ED-53).

The bonus media paths are adapters behind plain HTTP ports. These typed
models cross the boundaries between the API, the media service, the provider
adapters and the refund handler, so no raw provider payload ever reaches
feature code.
"""

from dataclasses import dataclass
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field

from src.domain.errors import DomainError

VISION_REASON_MAX_CHARS: int = 200
"""The maximum stored and returned vision reason length."""


class MediaKind(StrEnum):
    """The bounded upload kinds accepted by the media endpoint."""

    IMAGE = "image"
    AUDIO = "audio"


class VisionVerdict(StrEnum):
    """The bounded vision assessment recorded on an action request."""

    DAMAGED = "damaged"
    NOT_DAMAGED = "not_damaged"
    UNCERTAIN = "uncertain"
    UNAVAILABLE = "unavailable"


def has_verified_damage_photo(
    image_reference: str | None, vision_verdict: str | None
) -> bool:
    """Whether a required damage photo has a damaged verdict and reference."""
    return bool(image_reference) and vision_verdict == VisionVerdict.DAMAGED.value


def photo_block_template_kind(
    image_reference: str | None, vision_verdict: str | None
) -> str:
    """Return the localized template kind for an unmet photo requirement."""
    if not image_reference:
        return "photo-required"
    if vision_verdict == VisionVerdict.NOT_DAMAGED.value:
        return "photo-not-damaged"
    if vision_verdict == VisionVerdict.UNAVAILABLE.value:
        return "photo-unavailable"
    return "photo-uncertain"


class MediaValidationError(DomainError):
    """An upload failed the local media type, signature or size checks."""


class MediaTenantNotFoundError(DomainError):
    """An upload named a tenant that does not exist."""


class MediaProviderError(DomainError):
    """A media provider call failed or returned an invalid response."""


class MediaUploadInfo(BaseModel):
    """One stored upload reference returned to the customer boundary."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    reference: str = Field(min_length=1)
    kind: MediaKind
    media_type: str = Field(min_length=1)
    size_bytes: int = Field(gt=0)
    sha256: str = Field(min_length=64, max_length=64)


class AsrTranscript(BaseModel):
    """One voice transcription with its adapter metadata and usage."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    text: str = Field(min_length=1)
    provider: str = Field(min_length=1)
    model: str = Field(min_length=1)
    latency_ms: int = Field(ge=0)
    prompt_tokens: int = Field(default=0, ge=0)
    completion_tokens: int = Field(default=0, ge=0)
    cached_tokens: int = Field(default=0, ge=0)


class VisionAssessment(BaseModel):
    """One damage photo assessment from the vision port with usage."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    verdict: VisionVerdict
    reason: str = Field(min_length=1, max_length=VISION_REASON_MAX_CHARS)
    provider: str = Field(min_length=1)
    model: str = Field(min_length=1)
    latency_ms: int = Field(ge=0)
    prompt_tokens: int = Field(default=0, ge=0)
    completion_tokens: int = Field(default=0, ge=0)
    cached_tokens: int = Field(default=0, ge=0)


class VoiceAttachment(BaseModel):
    """Transcription metadata carried on the pipeline envelope."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    reference: str = Field(min_length=1)
    media_type: str = Field(min_length=1)
    provider: str = Field(min_length=1)
    model: str = Field(min_length=1)
    latency_ms: int = Field(ge=0)
    characters: int = Field(ge=1)


class VisionAttachment(BaseModel):
    """Vision verdict metadata carried on the pipeline envelope."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    reference: str = Field(min_length=1)
    media_type: str = Field(min_length=1)
    verdict: VisionVerdict
    reason: str = Field(min_length=1, max_length=VISION_REASON_MAX_CHARS)
    provider: str = Field(min_length=1)
    model: str = Field(min_length=1)
    latency_ms: int = Field(ge=0)


@dataclass(frozen=True)
class MediaContent:
    """One loaded upload with its raw bytes for a media adapter."""

    reference: str
    tenant_code: str
    phone_e164: str
    kind: MediaKind
    media_type: str
    content: bytes
