"""Unit tests for deterministic message type classification (ED-65)."""

import pytest

from src.domain.message_types import (
    MessageInputKind,
    MessageType,
    classify_message_inputs,
    message_kinds_in_canonical_order,
)


def test_every_single_and_mixed_input_combination_classifies_deterministically() -> (
    None
):
    cases = [
        ((True, False, False), MessageType.TEXT, (MessageInputKind.TEXT,)),
        ((False, True, False), MessageType.IMAGE, (MessageInputKind.IMAGE,)),
        ((False, False, True), MessageType.VOICE, (MessageInputKind.VOICE,)),
        (
            (True, True, False),
            MessageType.MIXED,
            (MessageInputKind.TEXT, MessageInputKind.IMAGE),
        ),
        (
            (True, False, True),
            MessageType.MIXED,
            (MessageInputKind.TEXT, MessageInputKind.VOICE),
        ),
        (
            (False, True, True),
            MessageType.MIXED,
            (MessageInputKind.IMAGE, MessageInputKind.VOICE),
        ),
        (
            (True, True, True),
            MessageType.MIXED,
            (
                MessageInputKind.TEXT,
                MessageInputKind.IMAGE,
                MessageInputKind.VOICE,
            ),
        ),
    ]
    for (has_text, has_image, has_voice), expected_type, expected_kinds in cases:
        message_type, kinds = classify_message_inputs(
            has_text=has_text, has_image=has_image, has_voice=has_voice
        )
        assert message_type is expected_type
        assert kinds == expected_kinds


def test_empty_input_set_is_rejected() -> None:
    with pytest.raises(ValueError, match="at least one"):
        classify_message_inputs(has_text=False, has_image=False, has_voice=False)


def test_kinds_are_unique_and_ordered_canonically() -> None:
    assert message_kinds_in_canonical_order(
        (
            MessageInputKind.VOICE,
            MessageInputKind.TEXT,
            MessageInputKind.VOICE,
        )
    ) == (MessageInputKind.TEXT, MessageInputKind.VOICE)
    with pytest.raises(ValueError, match="at least one"):
        message_kinds_in_canonical_order(())
