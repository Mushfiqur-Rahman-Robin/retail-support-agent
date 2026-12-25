"""Shared handler helpers: fact blocks, localization and composer fallback.

Handlers read and write only through repositories inside the caller's
conversation claim transaction. Reply composition phrases resolved facts
only; a model failure falls back to the deterministic in-language template
(EC-L-07). Personal data in the fact block is bounded to this customer.
"""

from sqlalchemy.ext.asyncio import AsyncConnection

from src.domain.actions import HandlerOutcome
from src.domain.confirmation import PendingQuote
from src.domain.language import Language
from src.domain.ports import (
    AllProvidersDownError,
    ChatMessage,
    InvalidOutputError,
    LlmPort,
    TokenBudgetExceededError,
)
from src.domain.templates import render_template
from src.infrastructure.audit_repository import AuditRepository
from src.infrastructure.intake_repository import IntakeRepository
from src.infrastructure.orders_repository import OrdersRepository, OwnedOrder
from src.observability import SpanName, observe_span, observe_stage
from src.policies.facts import PolicyFacts, policy_facts_text

STATUS_LABELS: dict[Language, dict[str, str]] = {
    Language.EN: {
        "placed": "placed",
        "packed": "packed",
        "shipped": "shipped",
        "delivered": "delivered",
        "cancelled": "cancelled",
        "unknown": "unknown",
    },
    Language.BANGLISH: {
        "placed": "placed",
        "packed": "packed",
        "shipped": "shipped",
        "delivered": "delivered",
        "cancelled": "cancelled",
        "unknown": "unknown",
    },
    Language.BN: {
        "placed": "গৃহীত",
        "packed": "প্যাক করা",
        "shipped": "পাঠানো",
        "delivered": "পৌঁছে দেওয়া",
        "cancelled": "বাতিল",
        "unknown": "নিশ্চিত নয়",
    },
}
"""Localized order status labels for deterministic templates."""


def localized_status(status: str, language: Language) -> str:
    """Return the status label in the requested register."""
    return STATUS_LABELS[language].get(status, status)


def is_quarantined(order: OwnedOrder) -> bool:
    """Whether the order is quarantined or otherwise unverifiable."""
    return (
        order.quality_flags.quarantine_reason is not None or order.status == "unknown"
    )


def order_facts_block(order: OwnedOrder, policy_facts: PolicyFacts | None) -> str:
    """Build the resolved fact block for one owned order and its policy."""
    parts = [
        f"order_id: {order.order_id}",
        f"item: {order.item}",
        f"qty: {order.qty}",
        f"total_bdt: {order.total_bdt}",
        f"order_date: {order.order_date.isoformat()}",
        f"status: {order.status}",
        f"payment_method: {order.payment_method}",
    ]
    if order.address:
        parts.append(f"address: {order.address}")
    if policy_facts is not None:
        parts.append(policy_facts_text(policy_facts))
    return "; ".join(parts)


def listing_reply(orders: list[OwnedOrder], language: Language) -> str:
    """List the customer's own orders in a safe localized form (EC-A-09)."""
    if language is Language.BN:
        lines = [
            f"{order.order_id} ({order.item}, {localized_status(order.status, language)})"
            for order in orders
        ]
    else:
        lines = [f"{order.order_id} ({order.item}, {order.status})" for order in orders]
    prefix = {
        Language.EN: "Your orders: ",
        Language.BANGLISH: "Apnar order gulo: ",
        Language.BN: "আপনার অর্ডারগুলো: ",
    }[language]
    return prefix + "; ".join(lines)


def listing_facts(orders: list[OwnedOrder]) -> str:
    """Build resolved facts text covering the listing for output guardrail checks."""
    return "; ".join(
        f"{order.order_id} {order.item} {order.status}" for order in orders
    )


async def resolve_order_or_outcome(
    connection: AsyncConnection,
    *,
    tenant_code: str,
    phone_e164: str,
    order_refs: list[str],
    fallback_refs: list[str],
    language: Language,
    intent: str,
    policy_facts: PolicyFacts | None,
) -> tuple[OwnedOrder | None, HandlerOutcome | None]:
    """Resolve one target order or build the safe not-found/clarify outcome.

    Exactly one owned order reference resolves the target. A foreign or
    unknown id answers as not found with zero leak (FR-04). Several ids or
    no explicit reference list the customer's own orders (EC-A-08, EC-A-09).
    """
    repository = OrdersRepository(connection)
    refs = list(order_refs) if order_refs else list(fallback_refs)
    if len(refs) == 1:
        order = await repository.get_owned_order(tenant_code, refs[0], phone_e164)
        if order is None:
            return None, HandlerOutcome(
                reply=render_template("not-found", language),
                intent=intent,
                outcome="answered",
                resolved_facts_text=(
                    policy_facts_text(policy_facts) if policy_facts else ""
                ),
                check_warranty_duration=bool(
                    policy_facts and policy_facts.warranty_duration_forbidden
                ),
            )
        return order, None
    own_orders = await repository.list_owned_orders(tenant_code, phone_e164)
    if not own_orders:
        return None, HandlerOutcome(
            reply=render_template("not-found", language),
            intent=intent,
            outcome="clarified",
            resolved_facts_text=(
                policy_facts_text(policy_facts) if policy_facts else ""
            ),
        )
    return None, HandlerOutcome(
        reply=listing_reply(own_orders, language),
        intent=intent,
        outcome="clarified",
        allowed_order_ids=tuple(order.order_id for order in own_orders),
        resolved_facts_text=listing_facts(own_orders),
        check_warranty_duration=bool(
            policy_facts and policy_facts.warranty_duration_forbidden
        ),
    )


async def compose_reply(
    llm_client: LlmPort | None,
    *,
    language: str,
    facts_text: str,
    fallback: str,
    timeout_s: float,
) -> str:
    """Phrase the reply from resolved facts or return the template fallback."""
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
                (ChatMessage(role="user", content=f"Resolved facts:\n{facts_text}"),),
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


async def lapse_refund_if_pending(
    connection: AsyncConnection,
    *,
    tenant_code: str,
    phone_e164: str,
    event_db_id: int,
    reason: str,
) -> None:
    """Lapse an awaiting_confirmation refund when its quote is replaced or expires."""
    from src.infrastructure.action_repository import ActionRepository

    pending_payload, _expires = await IntakeRepository(
        connection
    ).get_pending_quote_state(tenant_code, phone_e164)
    if pending_payload is None:
        return
    quote = PendingQuote.model_validate(pending_payload)
    if quote.action_type != "refund_request" or quote.action_request_id is None:
        return
    actions = ActionRepository(connection)
    request = await actions.get_action_request_for_update(
        quote.action_request_id, tenant_code=tenant_code
    )
    if request is None or request.status != "awaiting_confirmation":
        return
    await actions.update_status(request.id, "lapsed")
    await AuditRepository(connection).record(
        actor_type="rule",
        actor_id="confirmation_gate",
        action="refund_transition",
        tenant_code=tenant_code,
        event_id=event_db_id,
        action_request_id=request.id,
        payload={"from": "awaiting_confirmation", "to": "lapsed", "reason": reason},
    )


def refund_method_description(
    payment_method: str | None,
    policy_facts: PolicyFacts | None,
    language: Language,
) -> str:
    """Describe the v1 refund method for prepaid and COD orders (SPEC 12.3)."""
    if payment_method == "cod":
        return {
            Language.EN: "your mobile account",
            Language.BANGLISH: "apnar mobile account e",
            Language.BN: "আপনার মোবাইল অ্যাকাউন্টে",
        }[language]
    days = None if policy_facts is None else policy_facts.refund_method_text
    if days:
        if language is Language.EN:
            return f"the original payment method in {days}"
        if language is Language.BANGLISH:
            return f"original payment method e {days} er moddhe"
        return f"আসল পেমেন্ট মেথডে {days} এর মধ্যে"
    return {
        Language.EN: "your original payment method",
        Language.BANGLISH: "apnar original payment method e",
        Language.BN: "আপনার আসল পেমেন্ট মেথডে",
    }[language]
