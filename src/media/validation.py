"""Local upload validation: media types, magic bytes and byte limits.

Uploads are untrusted input. The type header is normalized and checked
against a bounded allowlist, the bytes must carry the matching file
signature, and the route and service both enforce the configured size cap
before any adapter or database work.
"""

from src.config import Settings
from src.domain.media import MediaKind, MediaValidationError

VISION_ALLOWED_MEDIA_TYPES: frozenset[str] = frozenset(
    {"image/jpeg", "image/png", "image/webp"}
)
"""Image media types accepted by the vision intake path (ED-52)."""

VOICE_ALLOWED_MEDIA_TYPES: frozenset[str] = frozenset(
    {"audio/wav", "audio/x-wav", "audio/mpeg", "audio/mp3", "audio/ogg", "audio/webm"}
)
"""Audio media types accepted by the voice intake path (ED-53)."""


def normalize_media_type(kind: MediaKind, raw_media_type: str) -> str:
    """Normalize a Content-Type header and enforce the kind allowlist."""
    normalized = raw_media_type.split(";", 1)[0].strip().lower()
    allowed = (
        VISION_ALLOWED_MEDIA_TYPES
        if kind is MediaKind.IMAGE
        else VOICE_ALLOWED_MEDIA_TYPES
    )
    if normalized not in allowed:
        raise MediaValidationError(
            f"unsupported {kind.value} media type: {normalized or 'missing'}"
        )
    return normalized


def validate_media_size(kind: MediaKind, size_bytes: int, settings: Settings) -> None:
    """Reject empty or over limit payloads using configured caps."""
    limit = (
        settings.vision_max_image_bytes
        if kind is MediaKind.IMAGE
        else settings.voice_max_audio_bytes
    )
    if size_bytes <= 0:
        raise MediaValidationError(f"{kind.value} upload is empty")
    if size_bytes > limit:
        raise MediaValidationError(f"{kind.value} upload exceeds {limit} bytes")


def validate_media_bytes(kind: MediaKind, media_type: str, content: bytes) -> None:
    """Verify the declared type against the file signature (fail closed)."""
    if not content:
        raise MediaValidationError(f"{kind.value} upload is empty")
    if kind is MediaKind.IMAGE:
        valid = _looks_like_image(media_type, content)
    else:
        valid = _looks_like_audio(media_type, content)
    if not valid:
        raise MediaValidationError(
            f"{kind.value} bytes do not match declared media type {media_type}"
        )


def _looks_like_image(media_type: str, content: bytes) -> bool:
    """Check the image signatures of the allowlisted formats."""
    if media_type == "image/jpeg":
        return content.startswith(b"\xff\xd8\xff")
    if media_type == "image/png":
        return content.startswith(b"\x89PNG\r\n\x1a\n")
    if media_type == "image/webp":
        return (
            len(content) >= 12 and content[:4] == b"RIFF" and content[8:12] == b"WEBP"
        )
    return False


def _looks_like_audio(media_type: str, content: bytes) -> bool:
    """Check the audio signatures of the allowlisted formats."""
    if media_type in {"audio/wav", "audio/x-wav"}:
        return (
            len(content) >= 12 and content[:4] == b"RIFF" and content[8:12] == b"WAVE"
        )
    if media_type in {"audio/mpeg", "audio/mp3"}:
        if content.startswith(b"ID3"):
            return True
        return len(content) >= 2 and content[0] == 0xFF and content[1] & 0xE0 == 0xE0
    if media_type == "audio/ogg":
        return content.startswith(b"OggS")
    if media_type == "audio/webm":
        return content.startswith(b"\x1a\x45\xdf\xa3")
    return False
