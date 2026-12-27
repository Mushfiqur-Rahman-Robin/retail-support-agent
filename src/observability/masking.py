"""Masking utilities for logs, spans and exported records (SPEC Section 14).

Operational logs, traces and exported telemetry carry masked phone numbers
and truncated message content. Full fidelity stays only in the append only
database audit store. No secret value ever reaches a log line or span.
"""

import re
from collections.abc import Iterable, Mapping
from typing import cast

from pydantic import SecretStr

PHONE_MASK_PREFIX: str = "+880****"
"""The documented phone mask shape: +880****last4 (SPEC Section 14)."""

PHONE_PATTERN: str = r"(?:\+?880|0)1[3-9]\d{8}"
"""Bangladeshi mobile numbers in accepted local or international shapes."""

MESSAGE_EXPORT_MAX_CHARS: int = 80
"""Default truncation boundary for message text in exports."""

REDACTED_VALUE: str = "[REDACTED]"
"""Placeholder emitted in place of any secret value."""

SENSITIVE_KEY_MARKERS: tuple[str, ...] = (
    "api_key",
    "apikey",
    "secret",
    "password",
    "passwd",
    "authorization",
    "credential",
    "private_key",
    "session_token",
    "access_token",
    "refresh_token",
    "write_token",
)
"""Key fragments whose values are always redacted from exported records."""

CONTENT_KEY_MARKERS: tuple[str, ...] = (
    "text",
    "message_text",
    "reply",
    "content",
    "body",
)
"""Key names whose string values are truncated in exports (message content)."""

GENERATED_ID_KEYS: frozenset[str] = frozenset({"request_id", "trace_id", "span_id"})
"""Generated telemetry identifiers that must never be phone-masked."""


def mask_phone(phone: str) -> str:
    """Render a phone number as +880****last4, never exposing more digits."""
    digits = re.sub(r"\D", "", phone)
    if len(digits) < 4:
        return PHONE_MASK_PREFIX
    return f"{PHONE_MASK_PREFIX}{digits[-4:]}"


def mask_phone_in_text(text: str) -> str:
    """Replace every Bangladeshi phone occurrence inside text with its mask."""
    return re.sub(PHONE_PATTERN, lambda match: mask_phone(match.group(0)), text)


def truncate_text(text: str, max_chars: int = MESSAGE_EXPORT_MAX_CHARS) -> str:
    """Truncate exported message text, never returning the full long value."""
    if max_chars <= 0:
        return ""
    if len(text) <= max_chars:
        return text
    return f"{text[:max_chars]}..."


def _is_sensitive_key(key: str) -> bool:
    """Whether a log attribute key carries a secret value."""
    lowered = key.lower()
    return any(marker in lowered for marker in SENSITIVE_KEY_MARKERS)


def _is_content_key(key: str) -> bool:
    """Whether a log attribute key carries customer message content."""
    lowered = key.lower()
    return any(
        lowered == marker or lowered.endswith(f"_{marker}")
        for marker in CONTENT_KEY_MARKERS
    )


def sanitize_value(value: object, *, key: str = "") -> object:
    """Return a telemetry-safe copy of a value for logs and span attributes."""
    if key and _is_sensitive_key(key):
        return REDACTED_VALUE
    if isinstance(value, SecretStr):
        return REDACTED_VALUE
    if isinstance(value, str):
        if key in GENERATED_ID_KEYS:
            return value
        masked = mask_phone_in_text(value)
        if key and _is_content_key(key):
            return truncate_text(masked)
        return masked
    if isinstance(value, bytes):
        decoded = value.decode("utf-8", errors="replace")
        masked = mask_phone_in_text(decoded)
        if key and _is_content_key(key):
            return truncate_text(masked)
        return masked
    if isinstance(value, Mapping):
        mapping = cast(Mapping[object, object], value)
        sanitized_dict: dict[str, object] = {}
        for item_key, item_value in mapping.items():
            key_text = str(item_key)
            sanitized_dict[key_text] = sanitize_value(item_value, key=key_text)
        return sanitized_dict
    if isinstance(value, (list, tuple, set, frozenset)):
        items = cast(Iterable[object], value)
        return [sanitize_value(item) for item in items]
    return value


def sanitize_record(mapping: Mapping[str, object]) -> dict[str, object]:
    """Sanitize every key and value of a log event or span attribute map."""
    return {key: sanitize_value(value, key=key) for key, value in mapping.items()}
