"""The intent extraction agent and the order lookup handler (FR-06, LOOK-1).

The extractor proposes intent and slots; the supervisor verifies every claim
against the database before acting (PRD Section 12: the supervisor never
interprets meaning). The lookup answers only from the customer's own order
facts, in language, with the composer phrasing and the code fallback
carrying the same facts when the model is down (EC-L-07).
"""

from pydantic import BaseModel, ConfigDict, Field

from src.domain.ports import (
    AllProvidersDownError,
    ChatMessage,
    InvalidOutputError,
    TokenBudgetExceededError,
)
from src.infrastructure.orders_repository import OrdersRepository, OwnedOrder
from src.llm.client import LlmClient
from src.llm.prompts import load_prompt

DEEP_LLM_TIMEOUT_S: float = 12.0
"""Deep calls (intent, composer) use the base timeout (SPEC Section 8)."""


class IntentExtraction(BaseModel):
    """The extractor's strict output contract (SPEC Section 8)."""

    model_config = ConfigDict(extra="forbid")

    intent: str = Field(
        pattern="^(order_status|cancel|address_change|refund_request|handover|policy_question|none)$"
    )
    order_refs: list[str] = Field(default_factory=list, max_length=5)
    address: str | None = None
    claim: str | None = None


async def extract_intent(
    llm_client: LlmClient, message_text: str
) -> IntentExtraction | None:
    """Extract the intent, or None when the model path fails closed (EC-F-04)."""
    prompt = load_prompt("intent-extractor", "v1")
    try:
        parsed, _ = await llm_client.complete_structured(
            prompt,
            (
                ChatMessage(role="system", content=prompt.content),
                ChatMessage(role="user", content=message_text),
            ),
            IntentExtraction,
            max_output_tokens=300,
            timeout_s=DEEP_LLM_TIMEOUT_S,
        )
    except (
        AllProvidersDownError,
        InvalidOutputError,
        TokenBudgetExceededError,
    ):
        return None
    return parsed


def resolve_order_facts(order: OwnedOrder) -> str:
    """Build the resolved fact block the composer receives (FR-14: facts only)."""
    quarantined = order.quality_flags.quarantine_reason is not None
    status = (
        "could not verify" if quarantined or order.status == "unknown" else order.status
    )
    return (
        f"order_id: {order.order_id}; item: {order.item}; qty: {order.qty}; "
        f"total_bdt: {order.total_bdt}; order_date: {order.order_date.isoformat()}; "
        f"status: {status}; payment_method: {order.payment_method}"
    )


def order_facts_reply(order: OwnedOrder, language: str) -> str:
    """Build the deterministic facts reply when the composer is down (EC-L-07)."""
    status_labels = {
        "bn": "স্ট্যাটাস",
        "banglish": "status",
        "en": "status",
    }
    label = status_labels.get(language, "status")
    quarantined = order.quality_flags.quarantine_reason is not None
    if quarantined or order.status == "unknown":
        return f"ORD-{order.order_id.replace('ORD-', '')}: {label} - could not verify"
    return (
        f"{order.order_id}: {label} {order.status}, {order.qty} x {order.item}, "
        f"{order.total_bdt} BDT, {order.order_date.isoformat()}"
    )


class LookupOutcome(BaseModel):
    """The lookup handler's reply decision."""

    model_config = ConfigDict(extra="forbid")

    reply: str
    intent: str
    outcome: str


async def handle_order_lookup(
    repository: OrdersRepository,
    tenant_code: str,
    phone_e164: str,
    order_refs: list[str],
    language: str,
    llm_client: LlmClient | None,
) -> LookupOutcome:
    """Resolve the order claims and answer from the customer's own facts.

    One reference: the order or the safe not found. Several references with
    any miss: the ambiguity path lists only own orders (EC-A-09). The
    composer phrases the resolved facts; a model failure falls back to the
    deterministic facts reply in language (EC-L-07).
    """
    from src.domain.language import Language
    from src.domain.templates import render_template

    resolved: OwnedOrder | None = None
    if len(order_refs) == 1:
        resolved = await repository.get_owned_order(
            tenant_code, order_refs[0], phone_e164
        )
        if resolved is None:
            return LookupOutcome(
                reply=render_template("not-found", Language(language)),
                intent="order_status",
                outcome="answered",
            )
        facts = resolve_order_facts(resolved)
        reply = await _compose_reply(
            llm_client, language, facts, fallback=order_facts_reply(resolved, language)
        )
        return LookupOutcome(reply=reply, intent="order_status", outcome="answered")
    # No reference at all, or several with misses: list own orders or ask.
    own_orders = await repository.list_owned_orders(tenant_code, phone_e164)
    if not own_orders:
        return LookupOutcome(
            reply=render_template("not-found", Language(language)),
            intent="order_status",
            outcome="clarified",
        )
    listing = "; ".join(
        f"{order.order_id} ({order.item}, {order.status})" for order in own_orders
    )
    return LookupOutcome(
        reply=f"{listing}",
        intent="order_status",
        outcome="clarified",
    )


async def _compose_reply(
    llm_client: LlmClient | None, language: str, facts: str, fallback: str
) -> str:
    """Phrase the reply from resolved facts, or fall back to the facts reply."""
    if llm_client is None:
        return fallback
    prompt = load_prompt("reply-composer", "v1")
    try:
        text, _ = await llm_client.complete_text(
            prompt,
            (
                ChatMessage(
                    role="system",
                    content=f"{prompt.content}\nRequested register: {language}",
                ),
                ChatMessage(role="user", content=f"Resolved facts:\n{facts}"),
            ),
            max_output_tokens=500,
            timeout_s=DEEP_LLM_TIMEOUT_S,
        )
    except (
        AllProvidersDownError,
        InvalidOutputError,
        TokenBudgetExceededError,
    ):
        return fallback
    return text if text.strip() else fallback
