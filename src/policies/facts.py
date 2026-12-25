"""Policy content parsing and typed factual metadata (POL-1, SPEC Section 11).

Policy versions store markdown content typed by the brand admin. The parser
extracts the structured facts handlers use to decide eligibility, windows
and delivery estimates, so the model only phrases resolved facts and never
invents a rule. Malformed content raises a typed validation error and is
never published.
"""

import re
from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from src.domain.values import OrderStatus

POLICY_HEADING_PATTERN: re.Pattern[str] = re.compile(r"^\s*#\s+\S+")
NOTICE_DATE_PATTERN: re.Pattern[str] = re.compile(
    r"##\s*Notice\s*\((\d{4}-\d{2}-\d{2})\)", re.IGNORECASE
)
BASE_RETURN_WINDOW_PATTERN: re.Pattern[str] = re.compile(
    r"Returns:\s*(?:within\s+)?(\d+)\s+days", re.IGNORECASE
)
NOTICE_RETURN_WINDOW_PATTERN: re.Pattern[str] = re.compile(
    r"Returns are now accepted within\s+(\d+)\s+days of delivery for sale "
    r"items and\s+(\d+)\s+days for all others",
    re.IGNORECASE,
)
SAREES_DECEMBER_PATTERN: re.Pattern[str] = re.compile(
    r"Sarees are sale items during December", re.IGNORECASE
)
DAMAGED_ITEMS_PATTERN: re.Pattern[str] = re.compile(
    r"Damaged items:\s*(.+)", re.IGNORECASE
)
FOOD_NO_RETURN_PATTERN: re.Pattern[str] = re.compile(
    r"Food items cannot be returned", re.IGNORECASE
)
DAMAGE_HOURS_PATTERN: re.Pattern[str] = re.compile(
    r"Damaged or expired items are refunded if reported within\s+(\d+)\s+hours",
    re.IGNORECASE,
)
CANCELLATION_UNTIL_SHIPPED_PATTERN: re.Pattern[str] = re.compile(
    r"Cancellation:\s*allowed until the order is shipped", re.IGNORECASE
)
COD_CANCEL_PATTERN: re.Pattern[str] = re.compile(
    r"COD orders can be cancelled any time before delivery", re.IGNORECASE
)
ADDRESS_BEFORE_SHIPPING_PATTERN: re.Pattern[str] = re.compile(
    r"Address change:\s*only before shipping", re.IGNORECASE
)
WARRANTY_PATTERN: re.Pattern[str] = re.compile(r"Warranty:\s*(.+)", re.IGNORECASE)
DOA_PATTERN: re.Pattern[str] = re.compile(
    r"except for dead-on-arrival units", re.IGNORECASE
)
DELIVERY_PATTERN: re.Pattern[str] = re.compile(
    r"Delivery:\s*(\d+)-(\d+)\s+days in Dhaka,\s*(\d+)-(\d+)\s+days outside Dhaka",
    re.IGNORECASE,
)
REFUND_METHOD_PATTERN: re.Pattern[str] = re.compile(
    r"Refunds go to the original payment method in\s+([0-9\-]+\s+working days)",
    re.IGNORECASE,
)
MIN_POLICY_CONTENT_CHARS: int = 30
"""Minimum content length so an empty or stub publish is rejected."""


class PolicyContentError(ValueError):
    """Policy content is malformed or has no recognizable policy rules."""


class PolicyFacts(BaseModel):
    """The resolved typed policy facts for one tenant version."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    tenant_code: str = Field(min_length=1)
    policy_version_id: int = Field(ge=1)
    version: int = Field(ge=1)
    effective_from: date
    content: str = Field(min_length=1)
    return_window_days: int | None = Field(default=None, ge=0)
    notice_effective_from: date | None = None
    notice_sale_return_window_days: int | None = Field(default=None, ge=0)
    notice_regular_return_window_days: int | None = Field(default=None, ge=0)
    sarees_sale_in_december: bool = False
    damage_report_hours: int | None = Field(default=None, ge=0)
    damaged_full_refund_or_exchange: bool = False
    photo_required: bool = False
    food_returns_allowed: bool = True
    dead_on_arrival_allowed: bool = False
    cancellation_until_status: str | None = None
    cod_cancel_before_delivery: bool = False
    cancellation_policy_silent: bool = False
    address_change_before_status: str | None = None
    address_change_policy_silent: bool = False
    warranty_duration_forbidden: bool = False
    warranty_statement: str | None = None
    delivery_inside_dhaka_days: tuple[int, int] | None = None
    delivery_outside_dhaka_days: tuple[int, int] | None = None
    refund_method_text: str | None = None
    refund_original_payment_method: bool = False

    def return_window_days_for_item(self, item: str, decision_date: date) -> int | None:
        """Resolve the applicable return window for an item and decision date.

        The Aurora notice applies by effective date and category: sarees are
        sale items during December, sale items carry the shorter window and
        every other item the regular notice window (EV-13, EV-14). Before
        the notice or for brands without a notice the base window applies.
        """
        if self.notice_effective_from is not None and decision_date >= (
            self.notice_effective_from
        ):
            lowered = item.lower()
            is_saree = "saree" in lowered
            is_sale = "sale" in lowered or (
                is_saree and decision_date.month == 12 and self.sarees_sale_in_december
            )
            if is_sale and self.notice_sale_return_window_days is not None:
                return self.notice_sale_return_window_days
            if not is_sale and self.notice_regular_return_window_days is not None:
                return self.notice_regular_return_window_days
        return self.return_window_days

    def is_sale_item(self, item: str, decision_date: date) -> bool:
        """Whether the item counts as a sale item at the decision date."""
        lowered = item.lower()
        if "sale" in lowered:
            return True
        return bool(
            "saree" in lowered
            and self.sarees_sale_in_december
            and decision_date.month == 12
            and self.notice_effective_from is not None
            and decision_date >= self.notice_effective_from
        )

    def cancellation_allowed(self, status: str, payment_method: str) -> bool | None:
        """Whether cancellation is allowed, or None when policy is silent.

        ByteKart allows cancellation until shipped. GreenLeaf allows COD
        cancellation any time before delivery. Aurora has no cancellation
        rule, so None routes to handover and never invents a rule (ED-09).
        """
        if self.cod_cancel_before_delivery and payment_method == "cod":
            if status in {
                OrderStatus.PLACED.value,
                OrderStatus.PACKED.value,
                OrderStatus.SHIPPED.value,
            }:
                return True
            if status == OrderStatus.DELIVERED.value:
                return False
            return None
        if self.cancellation_until_status is not None:
            return status in {OrderStatus.PLACED.value, OrderStatus.PACKED.value}
        if self.cancellation_policy_silent:
            return None
        return None

    def address_change_allowed(self, status: str) -> bool | None:
        """Whether an address change is allowed, or None when silent."""
        if self.address_change_before_status is not None:
            return status in {OrderStatus.PLACED.value, OrderStatus.PACKED.value}
        if self.address_change_policy_silent:
            return None
        return None

    def delivery_estimate(
        self, region: Literal["dhaka", "outside", "unknown"]
    ) -> tuple[int, int] | None:
        """Return the delivery window when the policy and region know one."""
        if region == "dhaka":
            return self.delivery_inside_dhaka_days
        if region == "outside":
            return self.delivery_outside_dhaka_days
        return None


class ParsedPolicyMetadata(BaseModel):
    """Parsed metadata before it is bound to one persisted version row."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    return_window_days: int | None = None
    notice_effective_from: date | None = None
    notice_sale_return_window_days: int | None = None
    notice_regular_return_window_days: int | None = None
    sarees_sale_in_december: bool = False
    damage_report_hours: int | None = None
    damaged_full_refund_or_exchange: bool = False
    photo_required: bool = False
    food_returns_allowed: bool = True
    dead_on_arrival_allowed: bool = False
    cancellation_until_status: str | None = None
    cod_cancel_before_delivery: bool = False
    cancellation_policy_silent: bool = True
    address_change_before_status: str | None = None
    address_change_policy_silent: bool = True
    warranty_duration_forbidden: bool = False
    warranty_statement: str | None = None
    delivery_inside_dhaka_days: tuple[int, int] | None = None
    delivery_outside_dhaka_days: tuple[int, int] | None = None
    refund_method_text: str | None = None
    refund_original_payment_method: bool = False


def parse_policy_content(content: str) -> ParsedPolicyMetadata:
    """Parse and validate policy markdown into structured metadata.

    Raises PolicyContentError for empty, stubbed or unrecognizable content so
    a malformed publish is rejected and the live version stays untouched
    (EC-P-09).
    """
    stripped = content.strip()
    if len(stripped) < MIN_POLICY_CONTENT_CHARS:
        raise PolicyContentError("policy content is too short")
    first_line = stripped.splitlines()[0] if stripped.splitlines() else ""
    if not POLICY_HEADING_PATTERN.match(first_line):
        raise PolicyContentError("policy content must start with a markdown heading")
    facts = _extract_patterns(stripped)
    recognized = sum(
        [
            facts.return_window_days is not None,
            facts.notice_sale_return_window_days is not None,
            facts.damage_report_hours is not None,
            facts.damaged_full_refund_or_exchange,
            facts.cod_cancel_before_delivery,
            facts.cancellation_until_status is not None,
            facts.address_change_before_status is not None,
            facts.warranty_statement is not None,
            facts.delivery_inside_dhaka_days is not None,
            facts.refund_method_text is not None,
        ]
    )
    if recognized == 0:
        raise PolicyContentError("policy content contains no recognizable policy rule")
    if facts.return_window_days is not None and facts.return_window_days < 0:
        raise PolicyContentError("return window cannot be negative")
    return facts


def _extract_patterns(content: str) -> ParsedPolicyMetadata:
    """Extract every known policy fact from validated content."""
    base_return_match = BASE_RETURN_WINDOW_PATTERN.search(content)
    notice_match = NOTICE_RETURN_WINDOW_PATTERN.search(content)
    notice_date_match = NOTICE_DATE_PATTERN.search(content)
    damaged_match = DAMAGED_ITEMS_PATTERN.search(content)
    damage_hours_match = DAMAGE_HOURS_PATTERN.search(content)
    warranty_match = WARRANTY_PATTERN.search(content)
    delivery_match = DELIVERY_PATTERN.search(content)
    refund_method_match = REFUND_METHOD_PATTERN.search(content)

    notice_effective: date | None = None
    if notice_date_match is not None:
        try:
            notice_effective = date.fromisoformat(notice_date_match.group(1))
        except ValueError as error:
            raise PolicyContentError(
                "notice effective date is not a valid ISO date"
            ) from error

    damaged_text = "" if damaged_match is None else damaged_match.group(1)
    damaged_full_refund_or_exchange = bool(
        damaged_match is not None
        and "refund" in damaged_text.lower()
        and "exchange" in damaged_text.lower()
    )
    photo_required = bool(
        damaged_match is not None and "photo required" in damaged_text.lower()
    )
    warranty_text = None if warranty_match is None else warranty_match.group(1).strip()
    warranty_duration_forbidden = bool(
        warranty_text is not None
        and (
            "must not state a duration" in warranty_text.lower()
            or "as printed on the box" in warranty_text.lower()
        )
    )
    delivery_inside = None
    delivery_outside = None
    if delivery_match is not None:
        low, high, out_low, out_high = (int(value) for value in delivery_match.groups())
        delivery_inside = (low, high)
        delivery_outside = (out_low, out_high)
    has_cancellation = bool(
        CANCELLATION_UNTIL_SHIPPED_PATTERN.search(content)
        or COD_CANCEL_PATTERN.search(content)
    )
    has_address = bool(ADDRESS_BEFORE_SHIPPING_PATTERN.search(content))
    return ParsedPolicyMetadata(
        return_window_days=(
            None if base_return_match is None else int(base_return_match.group(1))
        ),
        notice_effective_from=notice_effective,
        notice_sale_return_window_days=(
            None if notice_match is None else int(notice_match.group(1))
        ),
        notice_regular_return_window_days=(
            None if notice_match is None else int(notice_match.group(2))
        ),
        sarees_sale_in_december=bool(SAREES_DECEMBER_PATTERN.search(content)),
        damage_report_hours=(
            None if damage_hours_match is None else int(damage_hours_match.group(1))
        ),
        damaged_full_refund_or_exchange=damaged_full_refund_or_exchange,
        photo_required=photo_required,
        food_returns_allowed=not bool(FOOD_NO_RETURN_PATTERN.search(content)),
        dead_on_arrival_allowed=bool(DOA_PATTERN.search(content)),
        cancellation_until_status=(
            "shipped" if CANCELLATION_UNTIL_SHIPPED_PATTERN.search(content) else None
        ),
        cod_cancel_before_delivery=bool(COD_CANCEL_PATTERN.search(content)),
        cancellation_policy_silent=not has_cancellation,
        address_change_before_status=(
            "shipped" if ADDRESS_BEFORE_SHIPPING_PATTERN.search(content) else None
        ),
        address_change_policy_silent=not has_address,
        warranty_duration_forbidden=warranty_duration_forbidden,
        warranty_statement=warranty_text,
        delivery_inside_dhaka_days=delivery_inside,
        delivery_outside_dhaka_days=delivery_outside,
        refund_method_text=(
            None
            if refund_method_match is None
            else refund_method_match.group(1).strip()
        ),
        refund_original_payment_method=refund_method_match is not None,
    )


def build_policy_facts(
    *,
    tenant_code: str,
    policy_version_id: int,
    version: int,
    effective_from: date,
    content: str,
) -> PolicyFacts:
    """Bind parsed metadata to one persisted policy version row."""
    metadata = parse_policy_content(content)
    return PolicyFacts(
        tenant_code=tenant_code,
        policy_version_id=policy_version_id,
        version=version,
        effective_from=effective_from,
        content=content,
        **metadata.model_dump(),
    )


def policy_facts_text(facts: PolicyFacts) -> str:
    """Render typed facts as a grounding block for the composer and guardrail.

    The text includes every policy number the reply may legitimately state,
    including the resolved return windows and delivery estimates.
    """
    lines = [
        f"Brand policy version {facts.version} effective {facts.effective_from.isoformat()}.",
        facts.content.strip(),
    ]
    if facts.return_window_days is not None:
        lines.append(f"Base return window: {facts.return_window_days} days.")
    if facts.notice_effective_from is not None:
        lines.append(
            "Notice effective "
            f"{facts.notice_effective_from.isoformat()}: sale items "
            f"{facts.notice_sale_return_window_days} days, all others "
            f"{facts.notice_regular_return_window_days} days."
        )
    if facts.sarees_sale_in_december:
        lines.append("Sarees are sale items during December.")
    if facts.damage_report_hours is not None:
        lines.append(
            f"Damaged or expired items must be reported within "
            f"{facts.damage_report_hours} hours."
        )
    if (
        facts.delivery_inside_dhaka_days is not None
        and facts.delivery_outside_dhaka_days is not None
    ):
        inside = facts.delivery_inside_dhaka_days
        outside = facts.delivery_outside_dhaka_days
        lines.append(
            f"Delivery: {inside[0]}-{inside[1]} days in Dhaka, "
            f"{outside[0]}-{outside[1]} days outside Dhaka."
        )
    if facts.refund_method_text is not None:
        lines.append(
            f"Prepaid refunds go to the original payment method in "
            f"{facts.refund_method_text}."
        )
    if facts.warranty_duration_forbidden:
        lines.append("Warranty is as printed on the box; never state a duration.")
    return "\n".join(lines)
