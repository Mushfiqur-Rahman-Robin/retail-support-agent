"""Unit tests for policy metadata extraction and typed facts (POL-1)."""

from datetime import date

import pytest

from src.agents.handlers.policy import looks_like_policy_question
from src.domain.templates import TEMPLATES_ROOT
from src.policies.facts import (
    PolicyContentError,
    PolicyFacts,
    build_policy_facts,
    parse_policy_content,
    policy_facts_text,
)

SEED_POLICY_ROOT = TEMPLATES_ROOT.parents[2] / "data" / "seed" / "policies"


def _seed_content(name: str) -> str:
    return (SEED_POLICY_ROOT / name).read_text(encoding="utf-8")


def _facts(content_tenant: str, content: str) -> PolicyFacts:
    return build_policy_facts(
        tenant_code=content_tenant,
        policy_version_id=1,
        version=2 if "Notice" in content else 1,
        effective_from=date(2026, 11, 15) if "Notice" in content else date(2026, 3, 1),
        content=content,
    )


class TestPolicyParser:
    def test_aurora_v2_parses_notice_and_return_windows(self) -> None:
        facts = _facts("aurora", _seed_content("aurora.md"))
        assert facts.notice_effective_from == date(2026, 11, 15)
        assert facts.notice_sale_return_window_days == 3
        assert facts.notice_regular_return_window_days == 10
        assert facts.sarees_sale_in_december is True
        assert facts.damaged_full_refund_or_exchange is True
        assert facts.photo_required is True
        assert facts.cancellation_policy_silent is True
        assert facts.address_change_policy_silent is True
        assert facts.refund_method_text == "5-7 working days"
        assert facts.refund_original_payment_method is True

    def test_aurora_saree_december_uses_3_day_notice_window(self) -> None:
        facts = _facts("aurora", _seed_content("aurora.md"))
        assert (
            facts.return_window_days_for_item("Jamdani saree", date(2026, 12, 25)) == 3
        )
        assert facts.is_sale_item("Jamdani saree", date(2026, 12, 25)) is True

    def test_aurora_non_sale_item_uses_10_day_notice_window(self) -> None:
        facts = _facts("aurora", _seed_content("aurora.md"))
        assert (
            facts.return_window_days_for_item("Cotton kurti", date(2026, 12, 25)) == 10
        )
        assert facts.is_sale_item("Cotton kurti", date(2026, 12, 25)) is False

    def test_aurora_saree_outside_december_uses_regular_window(self) -> None:
        facts = _facts("aurora", _seed_content("aurora.md"))
        assert (
            facts.return_window_days_for_item("Jamdani saree", date(2026, 11, 20)) == 10
        )

    def test_aurora_before_notice_uses_base_window(self) -> None:
        facts = _facts("aurora", _seed_content("aurora.md"))
        assert (
            facts.return_window_days_for_item("Jamdani saree", date(2026, 10, 1)) == 7
        )

    def test_bytekart_policy_facts(self) -> None:
        facts = _facts("bytekart", _seed_content("bytekart.md"))
        assert facts.cancellation_until_status == "shipped"
        assert facts.cancellation_allowed("placed", "card") is True
        assert facts.cancellation_allowed("shipped", "card") is False
        assert facts.address_change_before_status == "shipped"
        assert facts.address_change_allowed("placed") is True
        assert facts.address_change_allowed("shipped") is False
        assert facts.warranty_duration_forbidden is True
        assert facts.warranty_statement == (
            "brand warranty as printed on the box. Support staff must not state a duration."
        )
        assert facts.return_window_days == 7
        assert facts.dead_on_arrival_allowed is True

    def test_greenleaf_policy_facts(self) -> None:
        facts = _facts("greenleaf", _seed_content("greenleaf.md"))
        assert facts.food_returns_allowed is False
        assert facts.damage_report_hours == 24
        assert facts.cod_cancel_before_delivery is True
        assert facts.cancellation_allowed("placed", "cod") is True
        assert facts.cancellation_allowed("shipped", "cod") is True
        assert facts.cancellation_allowed("delivered", "cod") is False
        assert facts.cancellation_allowed("placed", "card") is None
        assert facts.delivery_inside_dhaka_days == (2, 3)
        assert facts.delivery_outside_dhaka_days == (4, 6)
        assert facts.delivery_estimate("dhaka") == (2, 3)
        assert facts.delivery_estimate("outside") == (4, 6)
        assert facts.delivery_estimate("unknown") is None

    @pytest.mark.parametrize(
        "content",
        [
            "",
            "too short",
            "# Aurora\nUpdated: 2026-03-01\nNo recognizable rule here at all.",
            "Returns: within 7 days of delivery. No heading.",
            "# Aurora\n## Notice (2026-13-99)\nReturns are now accepted within 3 days "
            "of delivery for sale items and 10 days for all others.",
        ],
    )
    def test_malformed_content_rejected(self, content: str) -> None:
        with pytest.raises(PolicyContentError):
            parse_policy_content(content)

    def test_facts_text_includes_grounding_numbers(self) -> None:
        facts = _facts("aurora", _seed_content("aurora.md"))
        text = policy_facts_text(facts)
        assert "3 days" in text
        assert "10 days" in text
        assert "5-7 working days" in text
        assert "Base return window" in text

    @pytest.mark.parametrize(
        "question",
        [
            "can I exchange a damaged item?",
            "damaged item er bodle ki paoa jay?",
            "এক্সচেঞ্জ করা যাবে কি?",
        ],
    )
    def test_exchange_questions_route_to_policy_facts(self, question: str) -> None:
        assert looks_like_policy_question(question)
