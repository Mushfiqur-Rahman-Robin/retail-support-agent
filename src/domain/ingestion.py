"""Seed data ingestion cleaning pipeline (FR-05, SPEC Section 4.5).

Pure domain logic: raw rows go in, a typed report with a decision per row
comes out, and no function here performs I/O. Every raw row lands in exactly
one of three buckets (fixed, rejected, undecided) whose counts always equal
the raw row count exactly (AC-05.1). The bucket assignment rules, including
the choices SPEC leaves open, are recorded in ED-40.
"""

import json
import re
from datetime import date
from enum import StrEnum
from fractions import Fraction

from pydantic import BaseModel, ConfigDict, Field

from src.domain.errors import InvalidPhoneError
from src.domain.phone import normalize_bangladeshi_phone
from src.domain.values import OrderStatus, PaymentMethod

KNOWN_TENANT_CODES: frozenset[str] = frozenset({"aurora", "bytekart", "greenleaf"})
"""The three seed tenants (SPEC Section 6 tenants seed)."""

SLASH_DATE_PATTERN: str = r"^(\d{2})/(\d{2})/(\d{4})$"
ISO_DATE_PATTERN: str = r"^(\d{4})-(\d{2})-(\d{2})$"
TEXTUAL_DATE_PATTERN: str = r"^(\d{1,2}) ([A-Za-z]{3}) (\d{4})$"
MONTH_ABBREVIATIONS: dict[str, int] = {
    "jan": 1,
    "feb": 2,
    "mar": 3,
    "apr": 4,
    "may": 5,
    "jun": 6,
    "jul": 7,
    "aug": 8,
    "sep": 9,
    "oct": 10,
    "nov": 11,
    "dec": 12,
}
INTEGER_PATTERN: str = r"^-?\d+$"
NON_NEGATIVE_INTEGER_PATTERN: str = r"^\d+$"


class CleaningOutcome(StrEnum):
    """The bucket a raw row lands in: accepted (fixed), rejected, quarantined."""

    ACCEPTED = "accepted"
    REJECTED = "rejected"
    QUARANTINED = "quarantined"


class CleaningChange(StrEnum):
    """One recorded fix or flag on a raw row."""

    PHONE_NORMALIZED = "phone_normalized"
    ORDER_DATE_NORMALIZED = "order_date_normalized"
    DUPLICATE_ROW_DEDUPLICATED = "duplicate_row_deduplicated"
    MISSING_STATUS_LOADED_AS_UNKNOWN = "missing_status_loaded_as_unknown"


class CleaningReason(StrEnum):
    """Why a row is rejected or quarantined (never guessed values)."""

    UNKNOWN_TENANT = "unknown_tenant"
    INVALID_PHONE = "invalid_phone"
    NON_INTEGER_QUANTITY = "non_integer_quantity"
    NON_POSITIVE_QUANTITY = "non_positive_quantity"
    NON_INTEGER_TOTAL = "non_integer_total"
    NEGATIVE_TOTAL = "negative_total"
    IMPOSSIBLE_DATE = "impossible_date"
    ZERO_TOTAL = "zero_total"
    MISSING_STATUS = "missing_status"
    UNKNOWN_STATUS_VALUE = "unknown_status_value"
    UNKNOWN_PAYMENT_VALUE = "unknown_payment_value"
    MISSING_ITEM = "missing_item"
    NON_INTEGRAL_UNIT_PRICE = "non_integral_unit_price"
    INCONSISTENT_UNIT_PRICE = "inconsistent_unit_price"
    CONFLICTING_PAYLOAD = "conflicting_payload"


class QualityFlags(BaseModel):
    """What was fixed on a row, or why it is quarantined (SPEC Section 6)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    changes: tuple[CleaningChange, ...] = ()
    quarantine_reason: CleaningReason | None = None
    additional_reasons: tuple[CleaningReason, ...] = ()
    conflict_payloads: tuple[dict[str, str], ...] = ()

    def as_database_payload(self) -> dict[str, object]:
        """Serialize to the orders.quality_flags jsonb shape."""
        payload: dict[str, object] = {}
        if self.changes:
            payload["changes"] = tuple(change.value for change in self.changes)
        if self.quarantine_reason is not None:
            payload["quarantine_reason"] = self.quarantine_reason.value
        if self.additional_reasons:
            payload["additional_reasons"] = tuple(
                reason.value for reason in self.additional_reasons
            )
        if self.conflict_payloads:
            payload["conflict_payloads"] = list(self.conflict_payloads)
        return payload


class CleanedOrder(BaseModel):
    """One order row as it will be stored (strict, money integer BDT)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    tenant_code: str = Field(min_length=1)
    order_id: str = Field(min_length=1)
    phone_e164: str = Field(min_length=1)
    # Item is a plain string: accepted rows always carry a real item name
    # (the pipeline quarantines empty ones), while a quarantined row may
    # legitimately store an empty item (ED-40).
    item: str
    qty: int = Field(gt=0)
    total_bdt: int = Field(ge=0)
    order_date: date
    status: OrderStatus
    payment_method: PaymentMethod
    quality_flags: QualityFlags


class RowDecision(BaseModel):
    """The cleaning outcome for one raw row, with its evidence."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    row_number: int = Field(ge=1)
    tenant_code: str = ""
    order_id: str = ""
    outcome: CleaningOutcome
    changes: tuple[CleaningChange, ...] = ()
    reason: CleaningReason | None = None
    reasons: tuple[CleaningReason, ...] = ()
    order: CleanedOrder | None = None


class IngestionReport(BaseModel):
    """The complete, deterministic result of one ingestion pass."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    raw_row_count: int = Field(ge=0)
    source_sha256: str = Field(min_length=1)
    fixed_count: int = Field(ge=0)
    rejected_count: int = Field(ge=0)
    undecided_count: int = Field(ge=0)
    decisions: tuple[RowDecision, ...] = ()

    @property
    def stored_orders(self) -> tuple[CleanedOrder, ...]:
        """The orders the pipeline writes: accepted plus quarantined rows."""
        return tuple(
            decision.order for decision in self.decisions if decision.order is not None
        )


def _parse_order_date(raw_date: str) -> date | None:
    """Parse the three accepted date shapes, day first for slashes."""
    iso_match = re.fullmatch(ISO_DATE_PATTERN, raw_date)
    if iso_match:
        try:
            return date(
                int(iso_match.group(1)),
                int(iso_match.group(2)),
                int(iso_match.group(3)),
            )
        except ValueError:
            return None
    slash_match = re.fullmatch(SLASH_DATE_PATTERN, raw_date)
    if slash_match:
        try:
            return date(
                int(slash_match.group(3)),
                int(slash_match.group(2)),
                int(slash_match.group(1)),
            )
        except ValueError:
            return None
    textual_match = re.fullmatch(TEXTUAL_DATE_PATTERN, raw_date)
    if textual_match:
        month = MONTH_ABBREVIATIONS.get(textual_match.group(2).lower())
        if month is None:
            return None
        try:
            return date(int(textual_match.group(3)), month, int(textual_match.group(1)))
        except ValueError:
            return None
    return None


def _clean_one_row(row_number: int, raw_row: dict[str, str]) -> RowDecision:
    """Apply every cleaning rule to one raw row, collecting all evidence.

    Rejection short circuits at the first failing rule (evaluation order:
    tenant, phone, quantity, total, unit price), quarantine reasons
    accumulate, and the decision reports the first reject or quarantine
    reason. Rejections store nothing; quarantines store the row when an
    honest database value exists for every column (ED-40).
    """
    tenant_code = (raw_row.get("tenant") or "").strip()
    order_id = (raw_row.get("order_id") or "").strip()
    raw_phone = (raw_row.get("phone") or "").strip()
    item = (raw_row.get("item") or "").strip()
    raw_qty = (raw_row.get("qty") or "").strip()
    raw_total = (raw_row.get("total_bdt") or "").strip()
    raw_order_date = (raw_row.get("order_date") or "").strip()
    raw_status = (raw_row.get("status") or "").strip()
    raw_payment = (raw_row.get("payment") or "").strip()

    changes: list[CleaningChange] = []
    quarantine_reasons: list[CleaningReason] = []

    def rejected(reason: CleaningReason) -> RowDecision:
        return RowDecision(
            row_number=row_number,
            tenant_code=tenant_code,
            order_id=order_id,
            outcome=CleaningOutcome.REJECTED,
            changes=tuple(changes),
            reason=reason,
        )

    def decided(
        reasons: list[CleaningReason],
        payment_method: PaymentMethod,
        is_storable: bool,
        phone_e164: str,
        qty: int,
        total_bdt: int,
        order_date: date,
        status: OrderStatus,
    ) -> RowDecision:
        primary_reason = reasons[0] if reasons else None
        cleaned_order: CleanedOrder | None = None
        if is_storable:
            cleaned_order = CleanedOrder(
                tenant_code=tenant_code,
                order_id=order_id,
                phone_e164=phone_e164,
                item=item,
                qty=qty,
                total_bdt=total_bdt,
                order_date=order_date,
                status=status,
                payment_method=payment_method,
                quality_flags=QualityFlags(
                    changes=tuple(changes),
                    quarantine_reason=primary_reason,
                    additional_reasons=tuple(reasons[1:]),
                ),
            )
        if primary_reason is not None:
            return RowDecision(
                row_number=row_number,
                tenant_code=tenant_code,
                order_id=order_id,
                outcome=CleaningOutcome.QUARANTINED,
                changes=tuple(changes),
                reason=primary_reason,
                reasons=tuple(reasons),
                order=cleaned_order,
            )
        return RowDecision(
            row_number=row_number,
            tenant_code=tenant_code,
            order_id=order_id,
            outcome=CleaningOutcome.ACCEPTED,
            changes=tuple(changes),
            reason=None,
            order=cleaned_order,
        )

    if tenant_code not in KNOWN_TENANT_CODES:
        return rejected(CleaningReason.UNKNOWN_TENANT)

    try:
        phone_e164 = normalize_bangladeshi_phone(raw_phone)
    except InvalidPhoneError:
        return rejected(CleaningReason.INVALID_PHONE)
    if phone_e164 != raw_phone:
        changes.append(CleaningChange.PHONE_NORMALIZED)

    if not re.fullmatch(NON_NEGATIVE_INTEGER_PATTERN, raw_qty):
        return rejected(CleaningReason.NON_INTEGER_QUANTITY)
    qty = int(raw_qty)
    if qty <= 0:
        return rejected(CleaningReason.NON_POSITIVE_QUANTITY)

    if not re.fullmatch(INTEGER_PATTERN, raw_total):
        return rejected(CleaningReason.NON_INTEGER_TOTAL)
    total_bdt = int(raw_total)
    if total_bdt < 0:
        return rejected(CleaningReason.NEGATIVE_TOTAL)
    if total_bdt == 0:
        quarantine_reasons.append(CleaningReason.ZERO_TOTAL)

    order_date = _parse_order_date(raw_order_date)
    if order_date is None:
        return rejected(CleaningReason.IMPOSSIBLE_DATE)
    if order_date.isoformat() != raw_order_date:
        changes.append(CleaningChange.ORDER_DATE_NORMALIZED)

    if Fraction(total_bdt, qty).denominator != 1:
        return rejected(CleaningReason.NON_INTEGRAL_UNIT_PRICE)

    status = OrderStatus.UNKNOWN
    if not raw_status:
        quarantine_reasons.append(CleaningReason.MISSING_STATUS)
        changes.append(CleaningChange.MISSING_STATUS_LOADED_AS_UNKNOWN)
    elif raw_status.lower() == OrderStatus.UNKNOWN.value:
        quarantine_reasons.append(CleaningReason.UNKNOWN_STATUS_VALUE)
    else:
        try:
            status = OrderStatus(raw_status.lower())
        except ValueError:
            quarantine_reasons.append(CleaningReason.UNKNOWN_STATUS_VALUE)
            status = OrderStatus.UNKNOWN

    payment_method = PaymentMethod.COD
    is_storable = True
    try:
        payment_method = PaymentMethod(raw_payment.lower())
    except ValueError:
        # The payment bounded set has no unknown member and guessing is
        # forbidden (SPEC 4.5, EC-D-11): the row stays undecided but is not
        # stored, because there is no honest enum value to persist.
        quarantine_reasons.append(CleaningReason.UNKNOWN_PAYMENT_VALUE)
        is_storable = False

    if not item:
        quarantine_reasons.append(CleaningReason.MISSING_ITEM)

    return decided(
        quarantine_reasons,
        payment_method,
        is_storable,
        phone_e164,
        qty,
        total_bdt,
        order_date,
        status,
    )


def _dedupe_exact_rows(
    decisions: list[RowDecision], raw_rows: list[dict[str, str]]
) -> None:
    """Mark every exact duplicate copy as deduplicated (accepted, not stored)."""
    seen_rows: set[tuple[tuple[str, str], ...]] = set()
    for decision, raw_row in zip(decisions, raw_rows, strict=True):
        fingerprint = tuple(
            sorted((key, value.strip()) for key, value in raw_row.items())
        )
        if fingerprint in seen_rows:
            deduplicated = decision.model_copy(
                update={
                    "outcome": CleaningOutcome.ACCEPTED,
                    "changes": (
                        *decision.changes,
                        CleaningChange.DUPLICATE_ROW_DEDUPLICATED,
                    ),
                    "reason": None,
                    "order": None,
                }
            )
            decisions[decision.row_number - 1] = deduplicated
        else:
            seen_rows.add(fingerprint)


def _enforce_unit_price_consistency(decisions: list[RowDecision]) -> None:
    """Quarantine every row of an item group whose implied unit prices disagree.

    The item group is (tenant, lowercased item). Without a recorded price
    change history no member of a disagreeing group is trustworthy, so every
    member quarantines (ED-40). Only loaded rows with integral unit prices
    participate. Payload conflict rows are excluded: their evidence is kept
    intact in the stored quarantine row.
    """
    prices_by_item: dict[tuple[str, str], set[int]] = {}
    for decision in decisions:
        order = decision.order
        if order is None or decision.reason is CleaningReason.CONFLICTING_PAYLOAD:
            continue
        unit_price = order.total_bdt // order.qty
        prices_by_item.setdefault((order.tenant_code, order.item.lower()), set()).add(
            unit_price
        )
    for decision in decisions:
        order = decision.order
        if order is None or decision.reason is CleaningReason.CONFLICTING_PAYLOAD:
            continue
        unit_price = order.total_bdt // order.qty
        item_prices = prices_by_item[(order.tenant_code, order.item.lower())]
        if len(item_prices) > 1:
            reasons = decision.reasons or (
                (decision.reason,) if decision.reason is not None else ()
            )
            all_reasons = (*reasons, CleaningReason.INCONSISTENT_UNIT_PRICE)
            primary_reason = (
                decision.reason
                if decision.reason is not None
                else CleaningReason.INCONSISTENT_UNIT_PRICE
            )
            decisions[decision.row_number - 1] = decision.model_copy(
                update={
                    "outcome": CleaningOutcome.QUARANTINED,
                    "reason": primary_reason,
                    "reasons": all_reasons,
                    "order": None,
                }
            )


def _quarantine_conflicting_payloads(decisions: list[RowDecision]) -> None:
    """Quarantine same tenant and order id rows with differing payloads.

    EC-D-08 requires the conflicting rows to be quarantined with both
    payloads recorded. The first row is stored as a fail closed quarantine
    record carrying every conflicting payload in quality_flags, and every
    row in the conflict lands in the undecided bucket.
    """
    grouped: dict[tuple[str, str], list[tuple[RowDecision, CleanedOrder]]] = {}
    for decision in decisions:
        order = decision.order
        if order is None:
            continue
        key = (order.tenant_code, order.order_id)
        grouped.setdefault(key, []).append((decision, order))
    for members in grouped.values():
        if len(members) < 2:
            continue
        payloads: list[dict[str, str]] = []
        keys: set[str] = set()
        for _member, order in members:
            payload = {
                key: str(value)
                for key, value in order.model_dump(
                    mode="json", exclude={"quality_flags"}
                ).items()
            }
            payloads.append(payload)
            keys.add(json.dumps(payload, sort_keys=True))
        if len(keys) < 2:
            continue
        for index, (member, order) in enumerate(members):
            prior_reasons = member.reasons or (
                (member.reason,) if member.reason is not None else ()
            )
            all_reasons = (CleaningReason.CONFLICTING_PAYLOAD, *prior_reasons)
            updated_order = order
            if index == 0:
                additional = tuple(
                    dict.fromkeys(
                        (
                            *order.quality_flags.additional_reasons,
                            *prior_reasons,
                        )
                    )
                )
                quality_flags = order.quality_flags.model_copy(
                    update={
                        "quarantine_reason": CleaningReason.CONFLICTING_PAYLOAD,
                        "additional_reasons": additional,
                        "conflict_payloads": tuple(payloads),
                    }
                )
                updated_order = order.model_copy(
                    update={
                        "status": OrderStatus.UNKNOWN,
                        "quality_flags": quality_flags,
                    }
                )
            decisions[member.row_number - 1] = member.model_copy(
                update={
                    "outcome": CleaningOutcome.QUARANTINED,
                    "reason": CleaningReason.CONFLICTING_PAYLOAD,
                    "reasons": tuple(dict.fromkeys(all_reasons)),
                    "order": updated_order if index == 0 else None,
                }
            )


def clean_orders(raw_rows: list[dict[str, str]], source_sha256: str) -> IngestionReport:
    """Clean every raw row and produce the deterministic report.

    The per row decisions keep their file order, so the rendered report is
    byte identical for the same input file.
    """
    decisions = [
        _clean_one_row(row_number, raw_row)
        for row_number, raw_row in enumerate(raw_rows, start=1)
    ]
    _dedupe_exact_rows(decisions, raw_rows)
    _quarantine_conflicting_payloads(decisions)
    _enforce_unit_price_consistency(decisions)
    fixed_count = sum(
        1 for decision in decisions if decision.outcome is CleaningOutcome.ACCEPTED
    )
    rejected_count = sum(
        1 for decision in decisions if decision.outcome is CleaningOutcome.REJECTED
    )
    undecided_count = sum(
        1 for decision in decisions if decision.outcome is CleaningOutcome.QUARANTINED
    )
    return IngestionReport(
        raw_row_count=len(raw_rows),
        source_sha256=source_sha256,
        fixed_count=fixed_count,
        rejected_count=rejected_count,
        undecided_count=undecided_count,
        decisions=tuple(decisions),
    )


def _render_reasons(decision: RowDecision) -> str:
    """Render every fired reason deterministically for the report."""
    reasons = decision.reasons or (
        (decision.reason,) if decision.reason is not None else ()
    )
    return ", ".join(reason.value for reason in reasons)


def render_report_markdown(report: IngestionReport) -> str:
    """Render the deterministic markdown report (same input, same bytes)."""
    lines: list[str] = [
        "# Data Cleaning Report",
        "",
        "| Field | Value |",
        "|---|---|",
        f"| Raw rows | {report.raw_row_count} |",
        f"| Source sha256 | {report.source_sha256} |",
        f"| Fixed (accepted) | {report.fixed_count} |",
        f"| Rejected | {report.rejected_count} |",
        f"| Undecided (quarantined) | {report.undecided_count} |",
        f"| Accounting check | "
        f"{report.fixed_count + report.rejected_count + report.undecided_count}"
        f" == {report.raw_row_count} |",
        "",
    ]
    fixed_changes = [
        decision
        for decision in report.decisions
        if decision.outcome is CleaningOutcome.ACCEPTED
    ]
    lines.append("## Fixed changes")
    lines.append("")
    lines.append("| Row | Tenant | Order | Change |")
    lines.append("|---|---|---|---|")
    for decision in fixed_changes:
        for change in decision.changes:
            lines.append(
                f"| {decision.row_number} | {decision.tenant_code} | "
                f"{decision.order_id} | {change.value} |"
            )
    lines.append("")
    lines.append("## Rejected rows")
    lines.append("")
    lines.append("| Row | Tenant | Order | Reason | Recorded changes |")
    lines.append("|---|---|---|---|---|")
    for decision in report.decisions:
        if decision.outcome is CleaningOutcome.REJECTED:
            recorded = ", ".join(change.value for change in decision.changes) or "none"
            lines.append(
                f"| {decision.row_number} | {decision.tenant_code} | "
                f"{decision.order_id} | {_render_reasons(decision)} "
                f"| {recorded} |"
            )
    lines.append("")
    lines.append("## Quarantined rows (undecided, fail closed)")
    lines.append("")
    lines.append("| Row | Tenant | Order | Reason | Stored | Recorded changes |")
    lines.append("|---|---|---|---|---|---|")
    for decision in report.decisions:
        if decision.outcome is CleaningOutcome.QUARANTINED:
            stored = "yes" if decision.order is not None else "no"
            recorded = ", ".join(change.value for change in decision.changes) or "none"
            lines.append(
                f"| {decision.row_number} | {decision.tenant_code} | "
                f"{decision.order_id} | {_render_reasons(decision)} "
                f"| {stored} | {recorded} |"
            )
    lines.append("")
    return "\n".join(lines)
