"""Policy question handler grounded in resolved policy facts (FR-14, POL-1).

Answers return window, delivery estimate, cancellation and warranty
questions from structured facts only. The model never invents a window or
duration: deterministic templates are localized in all three registers and
state the order date anchor caveat when no delivery date exists (OQ-10).
Policy silence routes to handover (ED-09).
"""

from datetime import date

from sqlalchemy.ext.asyncio import AsyncConnection

from src.agents.handlers.handover import handle_handover
from src.domain.actions import HandlerOutcome
from src.domain.language import Language
from src.domain.templates import render_template
from src.policies.facts import PolicyFacts, policy_facts_text

RETURN_KEYWORDS: tuple[str, ...] = (
    "return",
    "ferot",
    "refund window",
    "koto din",
    "ফেরত",
    "কত দিন",
    "রিটার্ন",
)
DELIVERY_KEYWORDS: tuple[str, ...] = (
    "delivery",
    "deliver",
    "arrive",
    "kobe",
    "কবে",
    "ডেলিভারি",
    "পৌঁছাবে",
    "আসবে",
)
WARRANTY_KEYWORDS: tuple[str, ...] = (
    "warranty",
    "guarantee",
    "ওয়ারেন্টি",
    "ওয়ারেন্টি",
    "গ্যারান্টি",
)
CANCELLATION_KEYWORDS: tuple[str, ...] = (
    "cancel",
    "cancellation",
    "বাতিল",
)
SALEE_KEYWORDS: tuple[str, ...] = ("saree", "sarees", "শাড়ি", "saree")
KURTI_KEYWORDS: tuple[str, ...] = ("kurti", "কুর্তি")
DAMAGE_KEYWORDS: tuple[str, ...] = ("damage", "damaged", "expired", "chhera", "ছেঁড়া")
EXCHANGE_KEYWORDS: tuple[str, ...] = (
    "exchange",
    "replacement",
    "replace",
    "bodle",
    "binimoy",
    "এক্সচেঞ্জ",
    "বদল",
    "রিপ্লেসমেন্ট",
)


def looks_like_policy_question(text: str) -> bool:
    """Whether a message asks a policy question worth routing to facts."""
    lowered = text.casefold()
    return any(
        keyword in lowered
        for keyword in (
            *RETURN_KEYWORDS,
            *DELIVERY_KEYWORDS,
            *WARRANTY_KEYWORDS,
            *EXCHANGE_KEYWORDS,
        )
    )


def _window_sentence(
    facts: PolicyFacts,
    text: str,
    language: Language,
    decision_date: date,
) -> tuple[str, bool]:
    """Return (sentence, generic) for a return window question from facts."""
    lowered = text.casefold()
    if (
        facts.notice_effective_from is not None
        and decision_date >= facts.notice_effective_from
    ):
        mention_saree = any(keyword in lowered for keyword in SALEE_KEYWORDS)
        mention_kurti = any(keyword in lowered for keyword in KURTI_KEYWORDS)
        mention_sale = "sale" in lowered and "non sale" not in lowered
        if mention_saree:
            window = facts.return_window_days_for_item("saree", decision_date)
            sentence = {
                Language.EN: (
                    f"Under the current Aurora notice, sarees count as sale "
                    f"items in December and can be returned within {window} days."
                ),
                Language.BANGLISH: (
                    f"Bartaman Aurora notice onujayi December e saree sale "
                    f"item, tai {window} din er moddhe return kora jabe."
                ),
                Language.BN: (
                    f"বর্তমান Aurora নোটিশ অনুযায়ী ডিসেম্বরে শাড়ি সেল আইটেম, "
                    f"তাই {window} দিনের মধ্যে ফেরত দেওয়া যাবে।"
                ),
            }[language]
            return sentence, False
        if mention_kurti:
            window = facts.return_window_days_for_item("kurti", decision_date)
            sentence = {
                Language.EN: (
                    f"Under the current Aurora notice, regular items like a "
                    f"kurti can be returned within {window} days."
                ),
                Language.BANGLISH: (
                    f"Bartaman Aurora notice onujayi kurti er moto regular "
                    f"item {window} din er moddhe return kora jabe."
                ),
                Language.BN: (
                    f"বর্তমান Aurora নোটিশ অনুযায়ী কুর্তির মতো সাধারণ আইটেম "
                    f"{window} দিনের মধ্যে ফেরত দেওয়া যাবে।"
                ),
            }[language]
            return sentence, False
        if mention_sale:
            window = facts.return_window_days_for_item("sale", decision_date)
            sentence = {
                Language.EN: (
                    f"Under the current Aurora notice, sale items can be "
                    f"returned within {window} days."
                ),
                Language.BANGLISH: (
                    f"Bartaman Aurora notice onujayi sale item {window} din "
                    "er moddhe return kora jabe."
                ),
                Language.BN: (
                    f"বর্তমান Aurora নোটিশ অনুযায়ী সেল আইটেম {window} দিনের "
                    "মধ্যে ফেরত দেওয়া যাবে।"
                ),
            }[language]
            return sentence, False
        return "", True
    if facts.return_window_days is not None:
        window = facts.return_window_days
        sentence = {
            Language.EN: f"Returns are accepted within {window} days.",
            Language.BANGLISH: f"{window} din er moddhe return kora jabe.",
            Language.BN: f"{window} দিনের মধ্যে ফেরত দেওয়া যাবে।",
        }[language]
        return sentence, False
    if facts.food_returns_allowed is False and facts.damage_report_hours is not None:
        sentence = {
            Language.EN: (
                "Food items cannot be returned. Damaged or expired items are "
                f"refunded if reported within {facts.damage_report_hours} hours."
            ),
            Language.BANGLISH: (
                "Food item return kora jay na. Damaged ba expired item "
                f"{facts.damage_report_hours} ghontar moddhe janale refund kora jabe."
            ),
            Language.BN: (
                "খাদ্যপণ্য ফেরত দেওয়া যায় না। নষ্ট বা মেয়াদোত্তীর্ণ পণ্য "
                f"{facts.damage_report_hours} ঘণ্টার মধ্যে জানালে রিফান্ড করা হয়।"
            ),
        }[language]
        return sentence, False
    return "", True


def _delivery_sentence(facts: PolicyFacts, language: Language) -> str | None:
    """Render the delivery estimate from facts, or None when unavailable."""
    if (
        facts.delivery_inside_dhaka_days is None
        or facts.delivery_outside_dhaka_days is None
    ):
        return None
    inside = facts.delivery_inside_dhaka_days
    outside = facts.delivery_outside_dhaka_days
    return render_template(
        "policy-delivery",
        language,
        dhaka_days=f"{inside[0]}-{inside[1]}",
        outside_days=f"{outside[0]}-{outside[1]}",
    )


def _cancellation_sentence(facts: PolicyFacts, language: Language) -> str | None:
    """Render cancellation policy facts or None when the policy is silent."""
    if facts.cod_cancel_before_delivery:
        return {
            Language.EN: "COD orders can be cancelled any time before delivery.",
            Language.BANGLISH: "COD order delivery er age jekono somoy cancel kora jabe.",
            Language.BN: "COD অর্ডার ডেলিভারির আগে যেকোনো সময় বাতিল করা যাবে।",
        }[language]
    if facts.cancellation_until_status == "shipped":
        return {
            Language.EN: "Cancellation is allowed until the order is shipped.",
            Language.BANGLISH: "Order ship hobar age porjonto cancel kora jabe.",
            Language.BN: "অর্ডার পাঠানোর আগ পর্যন্ত বাতিল করা যাবে।",
        }[language]
    return None


async def handle_policy_question(
    connection: AsyncConnection,
    *,
    tenant_code: str,
    phone_e164: str,
    language: Language,
    policy_facts: PolicyFacts | None,
    text: str,
    order_refs: list[str],
    event_db_id: int,
    decision_date: date,
) -> HandlerOutcome:
    """Answer one policy question from resolved facts only."""
    if policy_facts is None:
        return await handle_handover(
            connection,
            tenant_code=tenant_code,
            phone_e164=phone_e164,
            language=language,
            reason="policy_unavailable_question",
            text=text,
            event_db_id=event_db_id,
            policy_version_id=None,
        )
    lowered = text.casefold()
    facts_text = policy_facts_text(policy_facts)
    generic = not order_refs
    if any(keyword in lowered for keyword in WARRANTY_KEYWORDS) or (
        policy_facts.warranty_duration_forbidden and "warranty" in lowered
    ):
        reply = render_template("warranty-statement", language)
        return HandlerOutcome(
            reply=reply,
            intent="policy_question",
            outcome="answered",
            resolved_facts_text=facts_text,
            check_warranty_duration=True,
            cacheable_generic=generic,
        )
    if any(keyword in lowered for keyword in DELIVERY_KEYWORDS):
        delivery = _delivery_sentence(policy_facts, language)
        if delivery is not None:
            return HandlerOutcome(
                reply=delivery,
                intent="policy_question",
                outcome="answered",
                resolved_facts_text=facts_text,
                check_warranty_duration=policy_facts.warranty_duration_forbidden,
                cacheable_generic=generic,
            )
        return await handle_handover(
            connection,
            tenant_code=tenant_code,
            phone_e164=phone_e164,
            language=language,
            reason="policy_silent_delivery",
            text=text,
            event_db_id=event_db_id,
            policy_version_id=policy_facts.policy_version_id,
        )
    if any(keyword in lowered for keyword in CANCELLATION_KEYWORDS):
        cancellation = _cancellation_sentence(policy_facts, language)
        if cancellation is not None:
            return HandlerOutcome(
                reply=cancellation,
                intent="policy_question",
                outcome="answered",
                resolved_facts_text=facts_text,
                check_warranty_duration=policy_facts.warranty_duration_forbidden,
                cacheable_generic=generic,
            )
        return await handle_handover(
            connection,
            tenant_code=tenant_code,
            phone_e164=phone_e164,
            language=language,
            reason="policy_silent_cancellation_question",
            text=text,
            event_db_id=event_db_id,
            policy_version_id=policy_facts.policy_version_id,
        )
    if any(keyword in lowered for keyword in EXCHANGE_KEYWORDS):
        if not policy_facts.damaged_full_refund_or_exchange:
            return await handle_handover(
                connection,
                tenant_code=tenant_code,
                phone_e164=phone_e164,
                language=language,
                reason="policy_silent_exchange_question",
                text=text,
                event_db_id=event_db_id,
                policy_version_id=policy_facts.policy_version_id,
            )
        reply = {
            Language.EN: (
                "For damaged items we can offer a full refund or an exchange."
                + (
                    " Please share a photo of the damaged item if you have one."
                    if policy_facts.photo_required
                    else ""
                )
            ),
            Language.BANGLISH: (
                "Damaged item er jonno full refund ba exchange dutoi paoa jay."
                + (
                    " Somvob hole damaged item er ekta photo pathaben."
                    if policy_facts.photo_required
                    else ""
                )
            ),
            Language.BN: (
                "ক্ষতিগ্রস্ত পণ্যের জন্য সম্পূর্ণ রিফান্ড বা এক্সচেঞ্জ দুটোই পাওয়া যায়।"
                + (
                    " সম্ভব হলে ক্ষতিগ্রস্ত পণ্যের একটি ছবি পাঠাবেন।"
                    if policy_facts.photo_required
                    else ""
                )
            ),
        }[language]
        return HandlerOutcome(
            reply=reply,
            intent="policy_question",
            outcome="answered",
            resolved_facts_text=facts_text,
            check_warranty_duration=policy_facts.warranty_duration_forbidden,
            cacheable_generic=generic,
        )
    if any(keyword in lowered for keyword in RETURN_KEYWORDS) or any(
        keyword in lowered for keyword in DAMAGE_KEYWORDS
    ):
        sentence, is_generic = _window_sentence(
            policy_facts, text, language, decision_date
        )
        if policy_facts.food_returns_allowed is False and (
            policy_facts.damage_report_hours is not None
        ):
            reply = sentence
        elif is_generic and policy_facts.notice_sale_return_window_days is not None:
            reply = render_template(
                "policy-return-window-generic",
                language,
                window_sentence=sentence,
                sale_days=str(policy_facts.notice_sale_return_window_days),
                regular_days=str(policy_facts.notice_regular_return_window_days),
            )
        elif sentence:
            reply = render_template(
                "policy-return-window",
                language,
                window_sentence=sentence,
            )
        else:
            reply = render_template("clarify", language)
        if reply != render_template("clarify", language):
            return HandlerOutcome(
                reply=reply,
                intent="policy_question",
                outcome="answered",
                resolved_facts_text=facts_text,
                check_warranty_duration=policy_facts.warranty_duration_forbidden,
                cacheable_generic=generic,
            )
    return HandlerOutcome(
        reply=render_template("clarify", language),
        intent="policy_question",
        outcome="clarified",
        resolved_facts_text=facts_text,
        check_warranty_duration=policy_facts.warranty_duration_forbidden,
        cacheable_generic=False,
    )
