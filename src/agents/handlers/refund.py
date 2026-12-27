"""Refund request handler (FR-09, FR-11, FR-12, SPEC Section 12).

Eligibility comes from the resolved brand policy and the stored order
status. The amount is always the stored order total, never the customer's
claimed figure (EC-Y-05). Above the configured threshold the request goes
straight to staff approval with no customer confirmation; at or below it
the exact action is quoted for deterministic confirmation. Repeat requests
return the existing state and never open a second money path.
"""

import re
from datetime import UTC, date, datetime, timedelta
from uuid import uuid4

from sqlalchemy.ext.asyncio import AsyncConnection

from src.agents.handlers.common import (
    is_quarantined,
    lapse_refund_if_pending,
    order_facts_block,
    refund_method_description,
    resolve_order_or_outcome,
)
from src.agents.handlers.handover import handle_handover
from src.config import Settings
from src.domain.actions import ActionSummary, HandlerOutcome
from src.domain.confirmation import (
    PendingQuote,
    build_confirmation_quote,
)
from src.domain.language import Language
from src.domain.media import (
    VisionAttachment,
    VisionVerdict,
    photo_block_template_kind,
)
from src.domain.templates import render_template
from src.infrastructure.action_repository import ActionRepository, ActionRequestRecord
from src.infrastructure.audit_repository import AuditRepository
from src.infrastructure.intake_repository import IntakeRepository
from src.infrastructure.orders_repository import OwnedOrder
from src.policies.facts import PolicyFacts

NO_PHOTO_PHRASES: tuple[str, ...] = (
    "chobi nei",
    "chobi nai",
    "photo nei",
    "photo nai",
    "amar kache ekhon chobi nei",
    "no photo",
    "no picture",
    "no image",
    "don't have a photo",
    "do not have a photo",
    "don't have photo",
    "do not have photo",
    "cannot provide a photo",
    "can't provide a photo",
    "cannot send a photo",
    "can't send a photo",
    "chobi dite parbo na",
    "chobi dite parchi na",
    "photo dite parbo na",
    "photo dite parchi na",
    "ছবি নেই",
    "ছবি নাই",
    "ছবি দিতে পারব না",
    "ছবি দিতে পারছি না",
)
"""Phrases where a customer says they do not have a damage photo."""

DAMAGE_KEYWORDS: tuple[str, ...] = (
    "damage",
    "damaged",
    "broken",
    "chhera",
    "chhilo",
    "ছেঁড়া",
    "নষ্ট",
    "ভাঙা",
    "expired",
    "dead",
    "doa",
    "not working",
    "faulty",
    "defect",
)
"""Claim words that indicate a damaged or non-working item."""

REFUND_STATUS_LABELS: dict[Language, dict[str, str]] = {
    Language.EN: {
        "requested": "recorded",
        "awaiting_confirmation": "awaiting your confirmation",
        "auto_approved": "approved",
        "pending_approval": "pending staff approval",
        "approved": "approved",
        "rejected": "rejected",
        "lapsed": "expired",
        "provider_pending": "being processed by the payment provider",
        "provider_unknown": "being reconciled with the payment provider",
        "succeeded": "completed",
        "failed": "failed",
    },
    Language.BANGLISH: {
        "requested": "record kora hoyeche",
        "awaiting_confirmation": "apnar confirmation er opkkha",
        "auto_approved": "approve hoyeche",
        "pending_approval": "staff approval er jonno pending",
        "approved": "approve hoyeche",
        "rejected": "reject hoyeche",
        "lapsed": "expire hoyeche",
        "provider_pending": "payment provider process korche",
        "provider_unknown": "payment provider er sathe reconcile hocche",
        "succeeded": "sompurno hoyeche",
        "failed": "byartho hoyeche",
    },
    Language.BN: {
        "requested": "নথিভুক্ত",
        "awaiting_confirmation": "আপনার নিশ্চিতকরণের অপেক্ষায়",
        "auto_approved": "অনুমোদিত",
        "pending_approval": "স্টাফ অনুমোদনের অপেক্ষমাণ",
        "approved": "অনুমোদিত",
        "rejected": "প্রত্যাখ্যাত",
        "lapsed": "মেয়াদোত্তীর্ণ",
        "provider_pending": "পেমেন্ট প্রোভাইডারে প্রক্রিয়াধীন",
        "provider_unknown": "পেমেন্ট প্রোভাইডারের সাথে মিলিয়ে দেখা হচ্ছে",
        "succeeded": "সম্পন্ন",
        "failed": "ব্যর্থ",
    },
}
"""Localized refund state labels for customer replies."""

REFUSAL_REASONS: dict[str, dict[Language, str]] = {
    "cancelled_order": {
        Language.EN: "the order is already cancelled",
        Language.BANGLISH: "order ta agei batil kora ache",
        Language.BN: "অর্ডারটি আগেই বাতিল করা হয়েছে",
    },
    "undelivered_order": {
        Language.EN: "the order has not been delivered yet",
        Language.BANGLISH: "order ta ekhono deliver hoyni",
        Language.BN: "অর্ডারটি এখনো ডেলিভারি হয়নি",
    },
    "outside_return_window": {
        Language.EN: "the return window for this item has passed",
        Language.BANGLISH: "ei item er return window periye geche",
        Language.BN: "এই আইটেমের রিটার্নের সময়সীমা পার হয়ে গেছে",
    },
    "food_items_not_returnable": {
        Language.EN: "food items cannot be returned",
        Language.BANGLISH: "food item return kora jay na",
        Language.BN: "খাদ্যপণ্য ফেরত দেওয়া যায় না",
    },
    "damage_report_after_window": {
        Language.EN: "damaged or expired items must be reported within 24 hours",
        Language.BANGLISH: "damaged ba expired item 24 ghontar moddhe janate hobe",
        Language.BN: "নষ্ট বা মেয়াদোত্তীর্ণ পণ্য ২৪ ঘণ্টার মধ্যে জানাতে হবে",
    },
    "bytekart_dead_on_arrival_only": {
        Language.EN: "refunds are only covered for dead-on-arrival units",
        Language.BANGLISH: "refund shudhu dead-on-arrival item er jonno",
        Language.BN: "রিফান্ড শুধু ডেড-অন-অ্যারাইভাল পণ্যের জন্য",
    },
    "no_refundable_amount": {
        Language.EN: "the order has no refundable amount",
        Language.BANGLISH: "order ta te refund korar moto taka nei",
        Language.BN: "অর্ডারটিতে রিফান্ড করার মতো টাকা নেই",
    },
}
"""Localized policy refusal reasons (the customer sees the reason stated)."""


def customer_has_no_photo(text: str) -> bool:
    """Whether the customer says they have no damage photo to provide."""
    normalized = " ".join(text.casefold().split())
    return any(phrase in normalized for phrase in NO_PHOTO_PHRASES)


def _claim_is_damage(claim_text: str) -> bool:
    """Whether the customer claim describes a damaged or faulty item."""
    lowered = claim_text.casefold()
    return any(keyword in lowered for keyword in DAMAGE_KEYWORDS)


def _eligibility(
    *,
    tenant_code: str,
    order: OwnedOrder,
    policy_facts: PolicyFacts,
    claim_text: str,
    report_date: date,
    decision_date: date,
) -> tuple[bool, str, bool]:
    """Return (eligible, reason, policy_silent) for one refund request."""
    damaged = _claim_is_damage(claim_text)
    days_since_order = (report_date - order.order_date).days
    if tenant_code == "aurora":
        if damaged and policy_facts.damaged_full_refund_or_exchange:
            return True, "damaged_item_policy", False
        window = policy_facts.return_window_days_for_item(order.item, decision_date)
        if window is None:
            if policy_facts.refund_original_payment_method or (
                policy_facts.return_window_days is not None
            ):
                return False, "outside_return_window", False
            return False, "policy_silent", True
        if days_since_order <= window:
            return True, "return_window_policy", False
        return False, "outside_return_window", False
    if tenant_code == "greenleaf":
        hours = policy_facts.damage_report_hours
        if hours is None:
            return False, "policy_silent", True
        if damaged and days_since_order * 24 <= hours:
            return True, "damage_within_report_window", False
        if damaged:
            return False, "damage_report_after_window", False
        return False, "food_items_not_returnable", False
    if tenant_code == "bytekart":
        if not policy_facts.warranty_duration_forbidden and not (
            policy_facts.dead_on_arrival_allowed or policy_facts.return_window_days
        ):
            return False, "policy_silent", True
        if damaged and policy_facts.dead_on_arrival_allowed:
            return True, "dead_on_arrival_policy", False
        if damaged:
            return True, "dead_on_arrival_policy", False
        return False, "bytekart_dead_on_arrival_only", False
    return False, "policy_silent", True


def _policy_note(policy_facts: PolicyFacts, language: Language) -> str:
    """Return the exchange/photo policy sentence where the policy states it."""
    if policy_facts.damaged_full_refund_or_exchange and policy_facts.photo_required:
        return {
            Language.EN: (
                "You may also choose an exchange. A damage photo is required "
                "for damaged-item refunds, and the checked photo is on file."
            ),
            Language.BANGLISH: (
                "Apni chaile exchange o nite paren. Damaged item refund er "
                "jonno photo abashyok, ebong check kora photo on file ache."
            ),
            Language.BN: (
                "আপনি চাইলে এক্সচেঞ্জও নিতে পারেন। ক্ষতিগ্রস্ত পণ্যের রিফান্ডের জন্য "
                "ছবি আবশ্যক, এবং যাচাই করা ছবিটি নথিতে আছে।"
            ),
        }[language]
    if policy_facts.photo_required:
        return {
            Language.EN: (
                "A damage photo is required for damaged-item refunds, and the "
                "checked photo is on file."
            ),
            Language.BANGLISH: (
                "Damaged item refund er jonno photo abashyok, ebong check kora "
                "photo on file ache."
            ),
            Language.BN: (
                "ক্ষতিগ্রস্ত পণ্যের রিফান্ডের জন্য ছবি আবশ্যক, এবং যাচাই করা ছবিটি নথিতে আছে।"
            ),
        }[language]
    return ""


async def _photo_gate_outcome(
    connection: AsyncConnection,
    *,
    tenant_code: str,
    order: OwnedOrder,
    language: Language,
    facts: str,
    check_warranty: bool,
    policy_facts: PolicyFacts,
    vision_input: VisionAttachment | None,
    event_db_id: int,
) -> "HandlerOutcome | None":
    """Enforce the required damage photo and vision check before acceptance.

    client policy states that damaged item refunds require a photo and the
    bonus brief requires a vision check before a refund goes to approval.
    Return a safe localized outcome with no money action when the photo is
    missing or the vision model did not confirm damage (ED-67).
    """
    audit = AuditRepository(connection)
    if vision_input is None:
        await audit.record(
            actor_type="rule",
            actor_id="photo_gate",
            action="refund_photo_required",
            tenant_code=tenant_code,
            event_id=event_db_id,
            payload={
                "order_id": order.order_id,
                "policy_version_id": policy_facts.policy_version_id,
                "reason": "missing_photo",
            },
        )
        return HandlerOutcome(
            reply=render_template("photo-required", language, order_id=order.order_id),
            intent="refund_request",
            outcome="clarified",
            allowed_order_ids=(order.order_id,),
            resolved_facts_text=facts,
            check_warranty_duration=check_warranty,
            order_refs=(order.order_id,),
        )
    if vision_input.verdict is VisionVerdict.DAMAGED:
        return None
    template_kind = photo_block_template_kind(
        vision_input.reference, vision_input.verdict.value
    )
    await audit.record(
        actor_type="rule",
        actor_id="photo_gate",
        action="refund_photo_blocked",
        tenant_code=tenant_code,
        event_id=event_db_id,
        payload={
            "order_id": order.order_id,
            "policy_version_id": policy_facts.policy_version_id,
            "vision_verdict": vision_input.verdict.value,
            "vision_reason": vision_input.reason,
            "image_reference": vision_input.reference,
        },
    )
    return HandlerOutcome(
        reply=render_template(template_kind, language, order_id=order.order_id),
        intent="refund_request",
        outcome=(
            "refused"
            if vision_input.verdict is VisionVerdict.NOT_DAMAGED
            else "clarified"
        ),
        allowed_order_ids=(order.order_id,),
        resolved_facts_text=facts,
        check_warranty_duration=check_warranty,
        order_refs=(order.order_id,),
    )


def _strip_claim_noise(text: str) -> str:
    """Keep a bounded claim string for the audit reason column."""
    cleaned = re.sub(r"\s+", " ", text).strip()
    return cleaned[:500]


VISION_RECORDABLE_STATUSES: frozenset[str] = frozenset(
    {"requested", "awaiting_confirmation", "pending_approval"}
)
"""Statuses where a damage photo verdict can still update the request."""


async def _record_vision_for_request(
    connection: AsyncConnection,
    *,
    request: ActionRequestRecord,
    vision_input: VisionAttachment | None,
    tenant_code: str,
    event_db_id: int,
) -> None:
    """Record a vision verdict and audit row once per distinct image verdict."""
    if vision_input is None:
        return
    if (
        request.image_reference == vision_input.reference
        and request.vision_verdict == vision_input.verdict.value
    ):
        return
    await ActionRepository(connection).record_vision_assessment(
        request.id,
        verdict=vision_input.verdict.value,
        reason=vision_input.reason,
        image_reference=vision_input.reference,
        media_type=vision_input.media_type,
    )
    await AuditRepository(connection).record(
        actor_type="system",
        actor_id="vision_check",
        action="vision_checked",
        tenant_code=tenant_code,
        event_id=event_db_id,
        action_request_id=request.id,
        payload={
            "verdict": vision_input.verdict.value,
            "reason": vision_input.reason,
            "provider": vision_input.provider,
            "model": vision_input.model,
            "image_reference": vision_input.reference,
            "media_type": vision_input.media_type,
            "latency_ms": vision_input.latency_ms,
        },
    )


async def _existing_refund_outcome(
    connection: AsyncConnection,
    *,
    existing: ActionRequestRecord,
    order: OwnedOrder,
    policy_facts: PolicyFacts,
    language: Language,
    tenant_code: str,
    phone_e164: str,
    event_db_id: int,
    settings: Settings,
    order_facts: str,
) -> HandlerOutcome:
    """Return an existing request's state or re-quote it (EC-Y-03, EC-Y-04)."""
    refund_method = refund_method_description(
        order.payment_method, policy_facts, language
    )
    threshold_reason = (
        "amount_above_auto_limit"
        if existing.amount_bdt > existing.threshold_bdt
        else "amount_within_auto_limit"
    )
    if existing.status == "awaiting_confirmation":
        intake = IntakeRepository(connection)
        raw_pending, _expires = await intake.get_pending_quote_state(
            tenant_code, phone_e164
        )
        same_pending = False
        if raw_pending is not None:
            try:
                pending = PendingQuote.model_validate(raw_pending)
                same_pending = pending.action_request_id == existing.id
            except ValueError:
                same_pending = False
        if not same_pending:
            await lapse_refund_if_pending(
                connection,
                tenant_code=tenant_code,
                phone_e164=phone_e164,
                event_db_id=event_db_id,
                reason="requoted_action",
            )
        quote = PendingQuote(
            action_type="refund_request",
            order_id=order.order_id,
            item=order.item,
            amount_bdt=existing.amount_bdt,
            idempotency_key=existing.idempotency_key,
            action_request_id=existing.id,
        )
        expires_at = datetime.now(UTC) + timedelta(
            seconds=settings.confirmation_ttl_seconds
        )
        await intake.set_pending_quote(
            tenant_code, phone_e164, quote.model_dump(mode="json"), expires_at
        )
        reply = build_confirmation_quote(quote, language)
        note = _policy_note(policy_facts, language)
        if note:
            reply = f"{reply} {note}"
        return HandlerOutcome(
            reply=reply,
            intent="refund_request",
            outcome="quoted",
            actions=(
                ActionSummary(
                    type="refund_request",
                    action_id=existing.id,
                    order_id=order.order_id,
                    amount_bdt=existing.amount_bdt,
                    status="awaiting_confirmation",
                    reason=threshold_reason,
                ),
            ),
            allowed_order_ids=(order.order_id,),
            resolved_facts_text=order_facts,
            check_warranty_duration=policy_facts.warranty_duration_forbidden,
            order_refs=(order.order_id,),
            quote_pending=True,
        )
    status_label = REFUND_STATUS_LABELS[language].get(existing.status, existing.status)
    reply = render_template(
        "refund-status",
        language,
        order_id=order.order_id,
        amount_bdt=str(existing.amount_bdt),
        status=status_label,
    )
    if existing.status not in {"rejected", "failed"}:
        note = _policy_note(policy_facts, language)
        if note and existing.status in {"awaiting_confirmation", "pending_approval"}:
            reply = f"{reply} {note}"
    return HandlerOutcome(
        reply=reply,
        intent="refund_request",
        outcome="answered",
        actions=(
            ActionSummary(
                type="refund_request",
                action_id=existing.id,
                order_id=order.order_id,
                amount_bdt=existing.amount_bdt,
                status=existing.status,
                reason=(
                    threshold_reason
                    if existing.status == "pending_approval"
                    else existing.reason
                ),
            ),
        ),
        allowed_order_ids=(order.order_id,),
        resolved_facts_text=f"{order_facts}; refund_method: {refund_method}",
        check_warranty_duration=policy_facts.warranty_duration_forbidden,
        order_refs=(order.order_id,),
    )


async def handle_refund_request(
    connection: AsyncConnection,
    *,
    tenant_code: str,
    phone_e164: str,
    language: Language,
    policy_facts: PolicyFacts | None,
    order_refs: list[str],
    fallback_refs: list[str],
    text: str,
    claim: str | None,
    event_db_id: int,
    report_date: date,
    decision_date: date,
    settings: Settings,
    vision_input: VisionAttachment | None = None,
) -> HandlerOutcome:
    """Evaluate, record and gate one refund request (FR-09, FR-12)."""
    if policy_facts is None:
        return await handle_handover(
            connection,
            tenant_code=tenant_code,
            phone_e164=phone_e164,
            language=language,
            reason="policy_unavailable_refund",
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
        intent="refund_request",
        policy_facts=policy_facts,
    )
    if terminal is not None:
        return terminal
    if order is None:
        raise RuntimeError("refund resolution returned no order")
    facts = order_facts_block(order, policy_facts)
    check_warranty = policy_facts.warranty_duration_forbidden
    if is_quarantined(order):
        return HandlerOutcome(
            reply=render_template("unknown-status", language),
            intent="refund_request",
            outcome="refused",
            allowed_order_ids=(order.order_id,),
            resolved_facts_text=facts,
            check_warranty_duration=check_warranty,
            order_refs=(order.order_id,),
        )
    actions_repo = ActionRepository(connection)
    audit = AuditRepository(connection)
    existing = await actions_repo.get_latest_refund_for_order(
        tenant_code, order.order_id, phone_e164
    )
    if existing is not None and existing.status != "lapsed":
        if existing.status in VISION_RECORDABLE_STATUSES:
            await _record_vision_for_request(
                connection,
                request=existing,
                vision_input=vision_input,
                tenant_code=tenant_code,
                event_db_id=event_db_id,
            )
        return await _existing_refund_outcome(
            connection,
            existing=existing,
            order=order,
            policy_facts=policy_facts,
            language=language,
            tenant_code=tenant_code,
            phone_e164=phone_e164,
            event_db_id=event_db_id,
            settings=settings,
            order_facts=facts,
        )
    if order.status == "cancelled":
        return _refused_outcome(
            order=order,
            language=language,
            reason_code="cancelled_order",
            facts=facts,
            check_warranty=check_warranty,
        )
    if order.status != "delivered":
        return _refused_outcome(
            order=order,
            language=language,
            reason_code="undelivered_order",
            facts=facts,
            check_warranty=check_warranty,
        )
    if order.total_bdt <= 0:
        return _refused_outcome(
            order=order,
            language=language,
            reason_code="no_refundable_amount",
            facts=facts,
            check_warranty=check_warranty,
        )
    claim_text = claim if claim and claim.strip() else text
    eligible, reason_code, policy_silent = _eligibility(
        tenant_code=tenant_code,
        order=order,
        policy_facts=policy_facts,
        claim_text=claim_text,
        report_date=report_date,
        decision_date=decision_date,
    )
    if policy_silent:
        return await handle_handover(
            connection,
            tenant_code=tenant_code,
            phone_e164=phone_e164,
            language=language,
            reason="policy_silent_refund",
            text=text,
            event_db_id=event_db_id,
            policy_version_id=policy_facts.policy_version_id,
        )
    if not eligible:
        if (
            policy_facts.photo_required
            and vision_input is None
            and await audit.has_photo_requirement_for_order(
                tenant_code=tenant_code,
                phone_e164=phone_e164,
                order_id=order.order_id,
            )
        ):
            photo_gate = await _photo_gate_outcome(
                connection,
                tenant_code=tenant_code,
                order=order,
                language=language,
                facts=facts,
                check_warranty=check_warranty,
                policy_facts=policy_facts,
                vision_input=None,
                event_db_id=event_db_id,
            )
            if photo_gate is not None:
                return photo_gate
        return _refused_outcome(
            order=order,
            language=language,
            reason_code=reason_code,
            facts=facts,
            check_warranty=check_warranty,
        )
    requires_photo = bool(policy_facts.photo_required and _claim_is_damage(claim_text))
    if requires_photo:
        photo_gate = await _photo_gate_outcome(
            connection,
            tenant_code=tenant_code,
            order=order,
            language=language,
            facts=facts,
            check_warranty=check_warranty,
            policy_facts=policy_facts,
            vision_input=vision_input,
            event_db_id=event_db_id,
        )
        if photo_gate is not None:
            return photo_gate
    amount_bdt = order.total_bdt
    request_id = str(uuid4())
    idempotency_key = f"refund:{tenant_code}:{order.order_id}:{amount_bdt}:{request_id}"
    threshold_bdt = settings.refund_auto_limit_bdt
    request = await actions_repo.insert_action_request(
        action_request_id=request_id,
        tenant_code=tenant_code,
        order_tenant_code=order.tenant_code,
        order_id=order.order_id,
        customer_phone_e164=phone_e164,
        action_type="refund",
        amount_bdt=amount_bdt,
        reason=(
            _strip_claim_noise(claim_text)
            if reason_code == "damaged_item_policy"
            else reason_code
        ),
        status="requested",
        idempotency_key=idempotency_key,
        threshold_bdt=threshold_bdt,
        requesting_event_id=event_db_id,
        policy_version_id=policy_facts.policy_version_id,
        is_photo_required=requires_photo,
    )
    await audit.record(
        actor_type="customer",
        actor_id=phone_e164,
        action="refund_request_created",
        tenant_code=tenant_code,
        event_id=event_db_id,
        action_request_id=request.id,
        payload={
            "order_id": order.order_id,
            "amount_bdt": amount_bdt,
            "threshold_bdt": threshold_bdt,
            "policy_version_id": policy_facts.policy_version_id,
            "eligibility_reason": reason_code,
            "claim": _strip_claim_noise(claim_text),
        },
    )
    await _record_vision_for_request(
        connection,
        request=request,
        vision_input=vision_input,
        tenant_code=tenant_code,
        event_db_id=event_db_id,
    )
    refund_method = refund_method_description(
        order.payment_method, policy_facts, language
    )
    policy_note = _policy_note(policy_facts, language)
    intake = IntakeRepository(connection)
    if amount_bdt > threshold_bdt:
        await lapse_refund_if_pending(
            connection,
            tenant_code=tenant_code,
            phone_e164=phone_e164,
            event_db_id=event_db_id,
            reason="new_refund_request",
        )
        await intake.clear_pending_quote(tenant_code, phone_e164)
        await actions_repo.update_status(request.id, "pending_approval")
        await audit.record(
            actor_type="rule",
            actor_id="threshold_gate",
            action="refund_transition",
            tenant_code=tenant_code,
            event_id=event_db_id,
            action_request_id=request.id,
            payload={
                "from": "requested",
                "to": "pending_approval",
                "amount_bdt": amount_bdt,
                "threshold_bdt": threshold_bdt,
            },
        )
        reply = render_template(
            "refund-pending-approval",
            language,
            order_id=order.order_id,
            item=order.item,
            amount_bdt=str(amount_bdt),
            refund_method=refund_method,
        )
        if policy_note:
            reply = f"{reply} {policy_note}"
        return HandlerOutcome(
            reply=reply,
            intent="refund_request",
            outcome="answered",
            actions=(
                ActionSummary(
                    type="refund_request",
                    action_id=request.id,
                    order_id=order.order_id,
                    amount_bdt=amount_bdt,
                    status="pending_approval",
                    reason="amount_above_auto_limit",
                ),
            ),
            allowed_order_ids=(order.order_id,),
            resolved_facts_text=f"{facts}; refund_method: {refund_method}",
            check_warranty_duration=check_warranty,
            order_refs=(order.order_id,),
        )
    await lapse_refund_if_pending(
        connection,
        tenant_code=tenant_code,
        phone_e164=phone_e164,
        event_db_id=event_db_id,
        reason="new_refund_request",
    )
    await actions_repo.update_status(request.id, "awaiting_confirmation")
    await audit.record(
        actor_type="rule",
        actor_id="threshold_gate",
        action="refund_transition",
        tenant_code=tenant_code,
        event_id=event_db_id,
        action_request_id=request.id,
        payload={
            "from": "requested",
            "to": "awaiting_confirmation",
            "amount_bdt": amount_bdt,
            "threshold_bdt": threshold_bdt,
        },
    )
    quote = PendingQuote(
        action_type="refund_request",
        order_id=order.order_id,
        item=order.item,
        amount_bdt=amount_bdt,
        idempotency_key=idempotency_key,
        action_request_id=request.id,
    )
    expires_at = datetime.now(UTC) + timedelta(
        seconds=settings.confirmation_ttl_seconds
    )
    await intake.set_pending_quote(
        tenant_code, phone_e164, quote.model_dump(mode="json"), expires_at
    )
    reply = build_confirmation_quote(quote, language)
    if policy_note:
        reply = f"{reply} {policy_note}"
    return HandlerOutcome(
        reply=reply,
        intent="refund_request",
        outcome="quoted",
        actions=(
            ActionSummary(
                type="refund_request",
                action_id=request.id,
                order_id=order.order_id,
                amount_bdt=amount_bdt,
                status="awaiting_confirmation",
                reason="amount_within_auto_limit",
            ),
        ),
        allowed_order_ids=(order.order_id,),
        resolved_facts_text=f"{facts}; refund_method: {refund_method}",
        check_warranty_duration=check_warranty,
        order_refs=(order.order_id,),
        quote_pending=True,
    )


def _refused_outcome(
    *,
    order: OwnedOrder,
    language: Language,
    reason_code: str,
    facts: str,
    check_warranty: bool,
) -> HandlerOutcome:
    """Build the localized policy refusal outcome."""
    reason = REFUSAL_REASONS.get(reason_code, {}).get(language, reason_code)
    reply = render_template(
        "refund-refused",
        language,
        order_id=order.order_id,
        reason=reason,
    )
    return HandlerOutcome(
        reply=reply,
        intent="refund_request",
        outcome="refused",
        allowed_order_ids=(order.order_id,),
        resolved_facts_text=facts,
        check_warranty_duration=check_warranty,
        order_refs=(order.order_id,),
    )
