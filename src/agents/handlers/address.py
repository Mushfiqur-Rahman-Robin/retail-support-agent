"""Address change handler (FR-08, ACT-1, ED-09).

Only ByteKart grants address changes while an order is not shipped. Aurora
and GreenLeaf are silent and route to handover. The handler parses the new
address, refuses shipped orders with the reason, treats an identical address
as a friendly no-op and stores changes with an audit record. An open refund
does not block the address change because both effects stay independent.
"""

import re

from sqlalchemy.ext.asyncio import AsyncConnection

from src.agents.handlers.common import (
    is_quarantined,
    localized_status,
    order_facts_block,
    resolve_order_or_outcome,
)
from src.agents.handlers.handover import handle_handover
from src.domain.actions import ActionSummary, HandlerOutcome
from src.domain.language import Language
from src.domain.templates import render_template
from src.infrastructure.audit_repository import AuditRepository
from src.infrastructure.orders_repository import OrdersRepository
from src.policies.facts import PolicyFacts

ADDRESS_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"(?:change\s+(?:the\s+)?address|new\s+address|address)\s+(?:to|is)\s+(?P<address>.+)",
        re.IGNORECASE | re.DOTALL,
    ),
    re.compile(
        r"(?:ঠিকানা|ঠিকানায়)\s*(?:পরিবর্তন\s*করে|বদলে|হবে)?\s*(?P<address>.+)",
        re.DOTALL,
    ),
    re.compile(
        r"thikana\s*(?:change\s*kore|poriborton\s*kore)?\s*(?P<address>.+)",
        re.IGNORECASE | re.DOTALL,
    ),
)
MIN_ADDRESS_CHARS: int = 5
"""Shortest parsed address treated as actionable rather than unparseable."""

ORDER_SUFFIX_PATTERN: re.Pattern[str] = re.compile(
    r"[\s,;]*(?:for\s+)?(?:order\s+)?ORD-\d+\s*$", re.IGNORECASE
)


def parse_address(explicit_address: str | None, text: str) -> str | None:
    """Return a cleaned actionable address or None when unparseable."""
    candidate = None if explicit_address is None else explicit_address.strip()
    if candidate and len(candidate) >= MIN_ADDRESS_CHARS:
        return candidate.rstrip(" .")
    for pattern in ADDRESS_PATTERNS:
        match = pattern.search(text)
        if match is None:
            continue
        captured = match.group("address").strip().rstrip(" .!?।")
        captured = ORDER_SUFFIX_PATTERN.sub("", captured).strip(" ,;")
        if len(captured) >= MIN_ADDRESS_CHARS and any(
            character.isalpha() for character in captured
        ):
            return captured
    return None


def _normalize_address(address: str) -> str:
    """Normalize whitespace and case for the identical-address no-op."""
    return " ".join(address.casefold().split())


async def handle_address_change(
    connection: AsyncConnection,
    *,
    tenant_code: str,
    phone_e164: str,
    language: Language,
    policy_facts: PolicyFacts | None,
    order_refs: list[str],
    fallback_refs: list[str],
    explicit_address: str | None,
    text: str,
    event_db_id: int,
) -> HandlerOutcome:
    """Validate, parse and apply one address change with audit."""
    if policy_facts is None:
        return await handle_handover(
            connection,
            tenant_code=tenant_code,
            phone_e164=phone_e164,
            language=language,
            reason="policy_unavailable_address_change",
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
        intent="address_change",
        policy_facts=policy_facts,
    )
    if terminal is not None:
        return terminal
    if order is None:
        raise RuntimeError("address resolution returned no order")
    facts = order_facts_block(order, policy_facts)
    check_warranty = policy_facts.warranty_duration_forbidden
    if is_quarantined(order):
        return HandlerOutcome(
            reply=render_template("unknown-status", language),
            intent="address_change",
            outcome="refused",
            allowed_order_ids=(order.order_id,),
            resolved_facts_text=facts,
            check_warranty_duration=check_warranty,
            order_refs=(order.order_id,),
        )
    allowed = policy_facts.address_change_allowed(order.status)
    if allowed is None:
        return await handle_handover(
            connection,
            tenant_code=tenant_code,
            phone_e164=phone_e164,
            language=language,
            reason="policy_silent_address_change",
            text=text,
            event_db_id=event_db_id,
            policy_version_id=policy_facts.policy_version_id,
        )
    if not allowed:
        return HandlerOutcome(
            reply=render_template(
                "address-refused",
                language,
                order_id=order.order_id,
                status=localized_status(order.status, language),
            ),
            intent="address_change",
            outcome="refused",
            allowed_order_ids=(order.order_id,),
            resolved_facts_text=facts,
            check_warranty_duration=check_warranty,
            order_refs=(order.order_id,),
        )
    new_address = parse_address(explicit_address, text)
    if new_address is None:
        return HandlerOutcome(
            reply=render_template("address-missing", language, order_id=order.order_id),
            intent="address_change",
            outcome="clarified",
            allowed_order_ids=(order.order_id,),
            resolved_facts_text=facts,
            check_warranty_duration=check_warranty,
            order_refs=(order.order_id,),
        )
    if order.address and _normalize_address(order.address) == _normalize_address(
        new_address
    ):
        return HandlerOutcome(
            reply=render_template(
                "address-unchanged",
                language,
                order_id=order.order_id,
                address=order.address,
            ),
            intent="address_change",
            outcome="answered",
            allowed_order_ids=(order.order_id,),
            resolved_facts_text=facts,
            check_warranty_duration=check_warranty,
            order_refs=(order.order_id,),
        )
    updated = await OrdersRepository(connection).update_address(
        tenant_code, order.order_id, phone_e164, new_address
    )
    if updated is None:
        raise RuntimeError("owned address update returned no row")
    await AuditRepository(connection).record(
        actor_type="rule",
        actor_id="address_handler",
        action="order_address_updated",
        tenant_code=tenant_code,
        event_id=event_db_id,
        payload={
            "order_id": order.order_id,
            "previous_address": order.address,
            "new_address": new_address,
            "policy_version_id": policy_facts.policy_version_id,
        },
    )
    updated_facts = order_facts_block(updated, policy_facts)
    return HandlerOutcome(
        reply=render_template(
            "address-updated",
            language,
            order_id=updated.order_id,
            address=new_address,
        ),
        intent="address_change",
        outcome="answered",
        actions=(
            ActionSummary(
                type="address_change",
                order_id=updated.order_id,
                status="updated",
                reason="address_change_before_shipping",
            ),
        ),
        allowed_order_ids=(updated.order_id,),
        resolved_facts_text=updated_facts,
        check_warranty_duration=check_warranty,
        order_refs=(updated.order_id,),
    )
