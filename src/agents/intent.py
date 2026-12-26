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

ORDER_REFERENCE_PATTERN: re.Pattern[str] = re.compile(r"\bORD-\d+\b", re.IGNORECASE)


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
            "v2",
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
    parsed.order_refs = [
        ref.strip().upper()
        for ref in parsed.order_refs
        if ORDER_REFERENCE_PATTERN.fullmatch(ref.strip())
    ]
    for extra in parsed.additional_intents:
        extra.order_refs = [
            ref.strip().upper()
            for ref in extra.order_refs
            if ORDER_REFERENCE_PATTERN.fullmatch(ref.strip())
        ]
    return parsed


HANDOVER_KEYWORDS: tuple[str, ...] = (
    "human",
    "agent",
    "support team",
    "manush",
    "মানুষ",
    "এজেন্ট",
    "সাপোর্ট",
)
REFUND_KEYWORDS: tuple[str, ...] = (
    "refund",
    "return money",
    "money back",
    "ferot",
    "taka ferot",
    "ফেরত",
    "রিফান্ড",
)
CANCEL_KEYWORDS: tuple[str, ...] = ("cancel", "batil", "বাতিল")
ADDRESS_KEYWORDS: tuple[str, ...] = ("address", "thikana", "ঠিকানা")
POLICY_KEYWORDS: tuple[str, ...] = (
    "return",
    "delivery",
    "warranty",
    "deliver",
    "exchange",
    "replacement",
    "kobe",
    "koto din",
    "কবে",
    "কত দিন",
    "ডেলিভারি",
    "ওয়ারেন্টি",
    "এক্সচেঞ্জ",
    "বদল",
    "রিপ্লেসমেন্ট",
)
STATUS_KEYWORDS: tuple[str, ...] = (
    "status",
    "where",
    "track",
    "tracking",
    "kothay",
    "কোথায়",
    "স্ট্যাটাস",
    "অবস্থা",
)


def deterministic_extract_intent(
    message_text: str,
    fallback_refs: list[str],
) -> IntentExtraction:
    """Extract transactional intent without a model when providers fail (FR-18).

    This is the deterministic fallback for model outages: clear keyword
    families and explicit order ids still route to the transactional
    handlers, which answer from store facts and templates.
    """
    refs = [match.upper() for match in ORDER_REFERENCE_PATTERN.findall(message_text)]
    unique_refs = list(dict.fromkeys(refs))
    lowered = message_text.casefold()
    context_refs = unique_refs or list(fallback_refs[:1])

    def has_any(keywords: tuple[str, ...]) -> bool:
        return any(keyword in lowered for keyword in keywords)

    address = has_any(ADDRESS_KEYWORDS)
    cancel = has_any(CANCEL_KEYWORDS) and not (
        "don't cancel" in lowered or "do not cancel" in lowered
    )
    if has_any(HANDOVER_KEYWORDS):
        return IntentExtraction(intent="handover", order_refs=unique_refs)
    if address and not cancel:
        return IntentExtraction(intent="address_change", order_refs=context_refs)
    if cancel:
        additional = (
            [IntentItem(intent="address_change", order_refs=context_refs)]
            if address
            else []
        )
        return IntentExtraction(
            intent="cancel",
            order_refs=context_refs,
            additional_intents=additional,
        )
    if has_any(POLICY_KEYWORDS) and not (has_any(REFUND_KEYWORDS) and unique_refs):
        return IntentExtraction(intent="policy_question", order_refs=unique_refs)
    if has_any(REFUND_KEYWORDS):
        return IntentExtraction(intent="refund_request", order_refs=context_refs)
    if unique_refs or has_any(STATUS_KEYWORDS):
        return IntentExtraction(intent="order_status", order_refs=unique_refs)
    return IntentExtraction(intent="none", order_refs=[])
