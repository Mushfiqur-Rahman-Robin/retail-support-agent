"""Bounded message content types and input kinds (ED-65).

Every stored event records what the customer actually sent before any
internal transcription: text, image, voice or a mixed combination, plus the
exact set of input kinds. The classification is deterministic and lives in
the domain package so the API, repository and tests share one definition.
"""

from collections.abc import Sequence
from enum import StrEnum

CANONICAL_INPUT_KIND_ORDER: tuple[str, ...] = ("text", "image", "voice")
"""Stable order used when persisting the included input kinds."""


class MessageType(StrEnum):
    """The bounded high level type of one customer message."""

    TEXT = "text"
    IMAGE = "image"
    VOICE = "voice"
    MIXED = "mixed"


class MessageInputKind(StrEnum):
    """The bounded input kinds that can make up a customer message."""

    TEXT = "text"
    IMAGE = "image"
    VOICE = "voice"


def classify_message_inputs(
    *,
    has_text: bool,
    has_image: bool,
    has_voice: bool,
) -> tuple[MessageType, tuple[MessageInputKind, ...]]:
    """Classify original customer inputs into type and canonical kinds.

    A single input kind yields its matching type. Two or three kinds yield
    mixed with every included kind in canonical text, image, voice order.
    An empty input set is invalid at the boundary and raises ValueError.
    """
    kinds: list[MessageInputKind] = []
    if has_text:
        kinds.append(MessageInputKind.TEXT)
    if has_image:
        kinds.append(MessageInputKind.IMAGE)
    if has_voice:
        kinds.append(MessageInputKind.VOICE)
    if not kinds:
        raise ValueError("at least one message input kind is required")
    if len(kinds) == 1:
        return MessageType(kinds[0].value), tuple(kinds)
    return MessageType.MIXED, tuple(kinds)


def message_kinds_in_canonical_order(
    kinds: Sequence[MessageInputKind],
) -> tuple[MessageInputKind, ...]:
    """Return unique input kinds in canonical persistence order."""
    unique = set(kinds)
    if not unique:
        raise ValueError("at least one message input kind is required")
    ordered = tuple(
        MessageInputKind(kind) for kind in CANONICAL_INPUT_KIND_ORDER if kind in unique
    )
    if len(ordered) != len(unique):
        raise ValueError("unknown message input kind")
    return ordered
