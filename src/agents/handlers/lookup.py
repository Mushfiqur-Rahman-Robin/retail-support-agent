"""Order lookup handler: answers only from the customer's own order facts.

The handler is read only and ownership scoped: every query carries the tenant
and the requesting phone (FR-04, FR-06). Quarantined orders answer honestly
with the localized unknown-status template and handover offer, never an
invented status (EV-18, AC-06.3). The composer phrases resolved facts in the
resolved register, with a deterministic in-language fallback when the model
is down (EC-L-07).
"""

from pydantic import BaseModel, ConfigDict

from src.domain.actions import HandlerOutcome
from src.domain.language import Language
from src.domain.ports import (
    AllProvidersDownError,
    ChatMessage,
    InvalidOutputError,
    LlmPort,
    TokenBudgetExceededError,
)
from src.domain.templates import render_template
from src.infrastructure.orders_repository import OrdersRepository, OwnedOrder
from src.observability import SpanName, observe_span, observe_stage
from src.policies.facts import PolicyFacts, policy_facts_text

STATUS_LABELS: dict[str, str] = {
    "placed": "placed",
    "packed": "packed",
    "shipped": "shipped",
    "delivered": "delivered",
    "cancelled": "cancelled",
    "unknown": "unknown",
}
"""The bounded order status vocabulary (SPEC Section 6)."""

BN_STATUS_LABELS: dict[str, str] = {
    "placed": "অর্ডার নেওয়া হয়েছে",
    "packed": "প্যাক করা হয়েছে",
    "shipped": "পাঠানো হয়েছে",
    "delivered": "পৌঁছে দেওয়া হয়েছে",
    "cancelled": "বাতিল করা হয়েছে",
    "unknown": "নিশ্চিত নয়",
}
"""Bangla status phrasing for the deterministic fallback."""


class LookupOutcome(BaseModel):
    """The lookup handler's reply decision."""

    model_config = ConfigDict(extra="forbid")

    reply: str
    intent: str
    outcome: str
    allowed_order_ids: tuple[str, ...] = ()
    resolved_facts_text: str = ""
    check_warranty_duration: bool = False


def to_handler_outcome(lookup: LookupOutcome) -> HandlerOutcome:
    """Convert a lookup outcome to the shared handler outcome shape."""
    return HandlerOutcome(
        reply=lookup.reply,
        intent=lookup.intent,
        outcome=lookup.outcome,
        allowed_order_ids=lookup.allowed_order_ids,
        resolved_facts_text=lookup.resolved_facts_text,
        check_warranty_duration=lookup.check_warranty_duration,
        order_refs=lookup.allowed_order_ids,
    )


def resolve_order_facts(order: OwnedOrder) -> str:
    """Build the resolved fact block the composer receives (FR-14: facts only)."""
    quarantined = order.quality_flags.quarantine_reason is not None
    status = (
        "could not verify" if quarantined or order.status == "unknown" else order.status
    )
    return (
        f"order_id: {order.order_id}; item: {order.item}; qty: {order.qty}; "
        f"total_bdt: {order.total_bdt}; order_date: {order.order_date.isoformat()}; "
        f"status: {status}; payment_method: {order.payment_method}; "
        "if status is unknown or unverified, offer a support team handover"
    )


def order_facts_reply(order: OwnedOrder, language: str) -> str:
    """Build the deterministic facts reply when the composer is down (EC-L-07)."""
    register = Language(language)
    quarantined = order.quality_flags.quarantine_reason is not None
    if quarantined or order.status == "unknown":
        return render_template("unknown-status", register)
    if register is Language.BN:
        status_label = BN_STATUS_LABELS.get(order.status, order.status)
        return (
            f"{order.order_id}: স্ট্যাটাস {status_label}, {order.qty} x "
            f"{order.item}, {order.total_bdt} BDT, {order.order_date.isoformat()}"
        )
    status_label = STATUS_LABELS.get(order.status, order.status)
    return (
        f"{order.order_id}: status {status_label}, {order.qty} x {order.item}, "
        f"{order.total_bdt} BDT, {order.order_date.isoformat()}"
    )


def _order_grounding(
    order: OwnedOrder, policy_facts: PolicyFacts | None
) -> tuple[tuple[str, ...], str, bool]:
    """Build allowed ids, facts text and warranty check for one order reply."""
    facts = resolve_order_facts(order)
    if policy_facts is not None:
        facts = f"{facts}; {policy_facts_text(policy_facts)}"
    return (
        (order.order_id,),
        facts,
        bool(policy_facts and policy_facts.warranty_duration_forbidden),
    )


async def handle_order_lookup(
    repository: OrdersRepository,
    tenant_code: str,
    phone_e164: str,
    order_refs: list[str],
    language: str,
    llm_client: LlmPort | None,
    timeout_s: float,
    policy_facts: PolicyFacts | None = None,
) -> LookupOutcome:
    """Resolve the order claims and answer from the customer's own facts.

    One reference: the order or the safe not found. Several references with
    any miss, or no reference: list the customer's own orders (EC-A-09). The
    composer phrases the resolved facts; a model failure falls back to the
    deterministic in-language facts reply (EC-L-07).
    """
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
                resolved_facts_text=(
                    policy_facts_text(policy_facts) if policy_facts else ""
                ),
                check_warranty_duration=bool(
                    policy_facts and policy_facts.warranty_duration_forbidden
                ),
            )
        allowed_ids, facts_text, check_warranty = _order_grounding(
            resolved, policy_facts
        )
        if (
            resolved.quality_flags.quarantine_reason is not None
            or resolved.status == "unknown"
        ):
            return LookupOutcome(
                reply=render_template("unknown-status", Language(language)),
                intent="order_status",
                outcome="answered",
                allowed_order_ids=allowed_ids,
                resolved_facts_text=facts_text,
                check_warranty_duration=check_warranty,
            )
        facts = resolve_order_facts(resolved)
        reply = await _compose_reply(
            llm_client,
            language,
            facts,
            fallback=order_facts_reply(resolved, language),
            timeout_s=timeout_s,
        )
        return LookupOutcome(
            reply=reply,
            intent="order_status",
            outcome="answered",
            allowed_order_ids=allowed_ids,
            resolved_facts_text=facts_text,
            check_warranty_duration=check_warranty,
        )
    own_orders = await repository.list_owned_orders(tenant_code, phone_e164)
    if not own_orders:
        return LookupOutcome(
            reply=render_template("not-found", Language(language)),
            intent="order_status",
            outcome="clarified",
            resolved_facts_text=(
                policy_facts_text(policy_facts) if policy_facts else ""
            ),
            check_warranty_duration=bool(
                policy_facts and policy_facts.warranty_duration_forbidden
            ),
        )
    listing = "; ".join(
        f"{order.order_id} ({order.item}, {order.status})" for order in own_orders
    )
    return LookupOutcome(
        reply=listing,
        intent="order_status",
        outcome="clarified",
        allowed_order_ids=tuple(order.order_id for order in own_orders),
        resolved_facts_text="; ".join(
            f"{order.order_id} {order.item} {order.status}" for order in own_orders
        ),
        check_warranty_duration=bool(
            policy_facts and policy_facts.warranty_duration_forbidden
        ),
    )


async def _compose_reply(
    llm_client: LlmPort | None,
    language: str,
    facts: str,
    fallback: str,
    timeout_s: float,
) -> str:
    """Phrase the reply from resolved facts, or fall back to the facts reply."""
    if llm_client is None:
        return fallback
    try:
        with (
            observe_stage("composer"),
            observe_span(
                SpanName.LLM_COMPOSER,
                {"prompt_id": "reply-composer", "language": language},
            ),
        ):
            text, _ = await llm_client.complete_text(
                "reply-composer",
                "v1",
                (ChatMessage(role="user", content=f"Resolved facts:\n{facts}"),),
                max_output_tokens=500,
                timeout_s=timeout_s,
                instruction_suffix=f"Requested register: {language}",
            )
    except (
        AllProvidersDownError,
        InvalidOutputError,
        TokenBudgetExceededError,
    ):
        return fallback
    return text if text.strip() else fallback
