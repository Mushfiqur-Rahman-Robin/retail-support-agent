"""Cancel handler: policy and status driven cancellation gate (FR-07, ACT-1).

ByteKart allows cancellation until shipped and GreenLeaf allows COD
cancellation before delivery. Aurora has no cancellation rule, so policy
silence routes to handover (ED-09). Cancellable orders are quoted first and
execute only on the deterministic affirmative handled by the supervisor
(ED-16, ED-26).
"""

from uuid import uuid4

from sqlalchemy.ext.asyncio import AsyncConnection

from src.agents.handlers.common import (
    is_quarantined,
    lapse_refund_if_pending,
    order_facts_block,
    resolve_order_or_outcome,
)
from src.agents.handlers.handover import handle_handover
from src.domain.actions import ActionSummary, HandlerOutcome
from src.domain.confirmation import PendingQuote, build_confirmation_quote
from src.domain.language import Language
from src.domain.templates import render_template
from src.infrastructure.intake_repository import IntakeRepository
from src.policies.facts import PolicyFacts


async def handle_cancel(
    connection: AsyncConnection,
    *,
    tenant_code: str,
    phone_e164: str,
    language: Language,
    policy_facts: PolicyFacts | None,
    order_refs: list[str],
    fallback_refs: list[str],
    text: str,
    event_db_id: int,
    confirmation_ttl_seconds: int = 600,
) -> HandlerOutcome:
    """Quote, refuse, acknowledge or hand over one cancellation request."""
    if policy_facts is None:
        return await handle_handover(
            connection,
            tenant_code=tenant_code,
            phone_e164=phone_e164,
            language=language,
            reason="policy_unavailable_cancel",
            text=text,
            event_db_id=event_db_id,
            policy_version_id=None,
        )
    order, terminal = await resolve_order_or_outcome(
        connection,
        tenant_code=tenant_code,
        phone_e164=phone_e164,
        order_refs=order_refs,
        fallback_refs=fallback_refs,
        language=language,
        intent="cancel",
        policy_facts=policy_facts,
    )
    if terminal is not None:
        return terminal
    if order is None:
        raise RuntimeError("cancel resolution returned no order")
    facts = order_facts_block(order, policy_facts)
    check_warranty = policy_facts.warranty_duration_forbidden
    if is_quarantined(order):
        return HandlerOutcome(
            reply=render_template("unknown-status", language),
            intent="cancel",
            outcome="refused",
            allowed_order_ids=(order.order_id,),
            resolved_facts_text=facts,
            check_warranty_duration=check_warranty,
            order_refs=(order.order_id,),
        )
    allowed = policy_facts.cancellation_allowed(order.status, order.payment_method)
    if allowed is None:
        return await handle_handover(
            connection,
            tenant_code=tenant_code,
            phone_e164=phone_e164,
            language=language,
            reason="policy_silent_cancel",
            text=text,
            event_db_id=event_db_id,
            policy_version_id=policy_facts.policy_version_id,
        )
    if order.status == "cancelled":
        return HandlerOutcome(
            reply=render_template(
                "cancel-already", language, order_id=order.order_id, item=order.item
            ),
            intent="cancel",
            outcome="answered",
            allowed_order_ids=(order.order_id,),
            resolved_facts_text=facts,
            check_warranty_duration=check_warranty,
            order_refs=(order.order_id,),
        )
    if not allowed:
        return HandlerOutcome(
            reply=render_template(
                "cancel-refused",
                language,
                order_id=order.order_id,
                item=order.item,
                status=order.status,
            ),
            intent="cancel",
            outcome="refused",
            allowed_order_ids=(order.order_id,),
            resolved_facts_text=facts,
            check_warranty_duration=check_warranty,
            order_refs=(order.order_id,),
        )
    intake = IntakeRepository(connection)
    await lapse_refund_if_pending(
        connection,
        tenant_code=tenant_code,
        phone_e164=phone_e164,
        event_db_id=event_db_id,
        reason="requoted_action",
    )
    quote = PendingQuote(
        action_type="cancel",
        order_id=order.order_id,
        item=order.item,
        idempotency_key=f"cancel:{uuid4().hex}",
    )
    from datetime import UTC, datetime, timedelta

    expires_at = datetime.now(UTC) + timedelta(seconds=confirmation_ttl_seconds)
    await intake.set_pending_quote(
        tenant_code,
        phone_e164,
        quote.model_dump(mode="json"),
        expires_at,
    )
    reply = build_confirmation_quote(quote, language)
    return HandlerOutcome(
        reply=reply,
        intent="cancel",
        outcome="quoted",
        actions=(
            ActionSummary(
                type="cancel",
                order_id=order.order_id,
                status="awaiting_confirmation",
                reason="confirmation_required",
            ),
        ),
        allowed_order_ids=(order.order_id,),
        resolved_facts_text=facts,
        check_warranty_duration=check_warranty,
        order_refs=(order.order_id,),
        quote_pending=True,
    )
