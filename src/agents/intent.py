"""Intent extraction agent (FR-06, SPEC Section 8).

The extractor proposes intent and slots through the model-agnostic LLM port;
the supervisor verifies every claim against the database before acting (PRD
Section 12: the supervisor never interprets meaning). A bare well-formed
order id is a deterministic read-only status shortcut with zero model calls
(SPEC 4.6).
"""

import re

from pydantic import BaseModel, ConfigDict, Field

from src.domain.ports import (
    AllProvidersDownError,
    ChatMessage,
    InvalidOutputError,
    LlmPort,
    TokenBudgetExceededError,
)

BARE_ORDER_ID_PATTERN: str = r"^\s*(ORD-\d+)\s*$"
"""A message that is only a well-formed order id (case-insensitive)."""


INTENT_PATTERN: str = (
    "^(order_status|cancel|address_change|refund_request|handover|"
    "policy_question|none)$"
)
"""The bounded intent enum mirrored from the database (SPEC Section 6)."""


class IntentItem(BaseModel):
    """One observed intent with its slots (multi-intent support, EC-A-12)."""

    model_config = ConfigDict(extra="forbid")

    intent: str = Field(pattern=INTENT_PATTERN)
    order_refs: list[str] = Field(default_factory=list, max_length=5)
    address: str | None = None
    claim: str | None = None


class IntentExtraction(IntentItem):
    """The extractor's strict output contract (SPEC Section 8).

    The primary intent is on the top level fields. additional_intents lists
    further unambiguous requests in the same message so no intent is ever
    silently dropped (EC-A-12).
    """

    model_config = ConfigDict(extra="forbid")

    additional_intents: list[IntentItem] = Field(
        default_factory=list[IntentItem], max_length=5
    )


def extract_bare_order_reference(message_text: str) -> str | None:
    """Return the order id when the message is only that id (SPEC 4.6)."""
    match = re.fullmatch(BARE_ORDER_ID_PATTERN, message_text, flags=re.IGNORECASE)
    if match is None:
        return None
    return match.group(1).upper()


async def extract_intent(
    llm_client: LlmPort,
    message_text: str,
    timeout_s: float,
    conversation_facts: str = "",
) -> IntentExtraction | None:
    """Extract the intent, or None when the model path fails closed (EC-F-04)."""
    bare_order_id = extract_bare_order_reference(message_text)
    if bare_order_id is not None:
        return IntentExtraction(intent="order_status", order_refs=[bare_order_id])
    content = message_text
    if conversation_facts:
        content = f"Conversation facts: {conversation_facts}\nMessage: {message_text}"
    try:
        parsed, _ = await llm_client.complete_structured(
            "intent-extractor",
            "v1",
            (ChatMessage(role="user", content=content),),
            IntentExtraction,
            max_output_tokens=300,
            timeout_s=timeout_s,
        )
    except (
        AllProvidersDownError,
        InvalidOutputError,
        TokenBudgetExceededError,
    ):
        return None
    return parsed
