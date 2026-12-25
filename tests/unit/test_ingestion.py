"""Unit tests for the seed cleaning pipeline (FR-05, SPEC Section 4.5, ED-40).

Every rule from the SPEC cleaning table has a named test, including the
exact seed anomalies. The tests are offline and pure: no database, no file
system.
"""

import pytest

from src.domain.ingestion import (
    CleaningChange,
    CleaningOutcome,
    CleaningReason,
    clean_orders,
    render_report_markdown,
)
from src.domain.phone import normalize_bangladeshi_phone

HEADER = {
    "order_id": "",
    "tenant": "",
    "phone": "",
    "item": "",
    "qty": "",
    "total_bdt": "",
    "order_date": "",
    "status": "",
    "payment": "",
}


def _row(**overrides: str) -> dict[str, str]:
    """One clean baseline row, overridden per test."""
    row = dict(HEADER)
    row.update(
        {
            "order_id": "ORD-9000",
            "tenant": "aurora",
            "phone": "+8801716252221",
            "item": "Cotton kurti",
            "qty": "2",
            "total_bdt": "2900",
            "order_date": "2026-12-20",
            "status": "placed",
            "payment": "bKash",
        }
    )
    row.update(overrides)
    return row


class TestPhoneNormalization:
    def test_all_four_formats_normalize_to_one_identity(self) -> None:
        assert normalize_bangladeshi_phone("01716252221") == "+8801716252221"
        assert normalize_bangladeshi_phone("+8801716252221") == "+8801716252221"
        assert normalize_bangladeshi_phone("8801716252221") == "+8801716252221"
        assert normalize_bangladeshi_phone("01716-252221") == "+8801716252221"

    def test_unallocated_operator_prefix_rejected(self) -> None:
        from src.domain.errors import InvalidPhoneError

        with pytest.raises(InvalidPhoneError):
            normalize_bangladeshi_phone("01116252221")

    def test_wrong_digit_count_rejected(self) -> None:
        from src.domain.errors import InvalidPhoneError

        with pytest.raises(InvalidPhoneError):
            normalize_bangladeshi_phone("017162522")

    def test_garbage_phone_rejected(self) -> None:
        from src.domain.errors import InvalidPhoneError

        with pytest.raises(InvalidPhoneError):
            normalize_bangladeshi_phone("hello")


class TestSeedAnomalies:
    def test_exact_duplicate_row_deduplicates_into_the_fixed_bucket(self) -> None:
        # The seed case: aurora ORD-1010 appears twice with missing status.
        # The first copy quarantines, the second exact copy deduplicates into
        # the fixed bucket, so 27 raw missing-status rows become 26 unique.
        first = _row(order_id="ORD-1010", status="", total_bdt="6800")
        report = clean_orders([dict(first), dict(first)], "sha")
        assert report.raw_row_count == 2
        assert report.fixed_count == 1
        assert report.rejected_count == 0
        assert report.undecided_count == 1
        deduped = [
            decision
            for decision in report.decisions
            if CleaningChange.DUPLICATE_ROW_DEDUPLICATED in decision.changes
        ]
        assert len(deduped) == 1
        assert deduped[0].order is None

    def test_negative_total_rejects(self) -> None:
        report = clean_orders([_row(total_bdt="-13600")], "sha")
        assert report.rejected_count == 1
        assert report.decisions[0].reason is CleaningReason.NEGATIVE_TOTAL

    def test_impossible_calendar_date_rejects(self) -> None:
        report = clean_orders([_row(order_date="31/11/2026")], "sha")
        assert report.rejected_count == 1
        assert report.decisions[0].reason is CleaningReason.IMPOSSIBLE_DATE

    def test_missing_status_quarantines_as_unknown(self) -> None:
        report = clean_orders([_row(status="")], "sha")
        assert report.undecided_count == 1
        decision = report.decisions[0]
        assert decision.reason is CleaningReason.MISSING_STATUS
        assert decision.order is not None
        assert decision.order.status.value == "unknown"
        assert CleaningChange.MISSING_STATUS_LOADED_AS_UNKNOWN in decision.changes

    def test_unknown_status_value_quarantines_never_guessed(self) -> None:
        report = clean_orders([_row(status="lost")], "sha")
        assert report.undecided_count == 1
        assert report.decisions[0].reason is CleaningReason.UNKNOWN_STATUS_VALUE

    def test_unknown_payment_value_quarantines_never_guessed(self) -> None:
        report = clean_orders([_row(payment="crypto")], "sha")
        assert report.undecided_count == 1
        decision = report.decisions[0]
        assert decision.reason is CleaningReason.UNKNOWN_PAYMENT_VALUE
        assert decision.order is None


class TestCleaningRules:
    def test_phone_formats_record_the_fix(self) -> None:
        report = clean_orders([_row(phone="01716-252221")], "sha")
        assert report.decisions[0].outcome is CleaningOutcome.ACCEPTED
        assert CleaningChange.PHONE_NORMALIZED in report.decisions[0].changes

    def test_slash_dates_parse_day_first(self) -> None:
        report = clean_orders([_row(order_date="07/12/2026")], "sha")
        decision = report.decisions[0]
        assert decision.outcome is CleaningOutcome.ACCEPTED
        assert decision.order is not None
        assert decision.order.order_date.isoformat() == "2026-12-07"
        assert CleaningChange.ORDER_DATE_NORMALIZED in decision.changes

    def test_textual_dates_parse_to_iso(self) -> None:
        report = clean_orders([_row(order_date="4 Dec 2026")], "sha")
        decision = report.decisions[0]
        assert decision.order is not None
        assert decision.order.order_date.isoformat() == "2026-12-04"

    def test_zero_total_quarantines(self) -> None:
        report = clean_orders([_row(total_bdt="0")], "sha")
        assert report.undecided_count == 1
        assert report.decisions[0].reason is CleaningReason.ZERO_TOTAL

    def test_zero_quantity_rejects(self) -> None:
        report = clean_orders([_row(qty="0")], "sha")
        assert report.rejected_count == 1
        assert report.decisions[0].reason is CleaningReason.NON_POSITIVE_QUANTITY

    def test_non_integer_quantity_rejects(self) -> None:
        report = clean_orders([_row(qty="2.5")], "sha")
        assert report.rejected_count == 1
        assert report.decisions[0].reason is CleaningReason.NON_INTEGER_QUANTITY

    def test_invalid_phone_rejects_fail_closed(self) -> None:
        report = clean_orders([_row(phone="01199999999")], "sha")
        assert report.rejected_count == 1
        assert report.decisions[0].reason is CleaningReason.INVALID_PHONE
        assert report.decisions[0].order is None

    def test_unknown_tenant_rejects_fail_closed(self) -> None:
        report = clean_orders([_row(tenant="unknownbrand")], "sha")
        assert report.rejected_count == 1
        assert report.decisions[0].reason is CleaningReason.UNKNOWN_TENANT
        assert report.decisions[0].order is None

    def test_non_integral_unit_price_rejects(self) -> None:
        report = clean_orders([_row(qty="3", total_bdt="1000")], "sha")
        assert report.rejected_count == 1
        assert report.decisions[0].reason is CleaningReason.NON_INTEGRAL_UNIT_PRICE

    def test_missing_item_quarantines_and_stores_empty(self) -> None:
        report = clean_orders([_row(item="")], "sha")
        assert report.undecided_count == 1
        decision = report.decisions[0]
        assert decision.reason is CleaningReason.MISSING_ITEM
        assert decision.order is not None
        assert decision.order.item == ""

    def test_inconsistent_unit_price_quarantines_the_whole_group(self) -> None:
        rows = [
            _row(order_id="ORD-A", item="Kurti", qty="2", total_bdt="2900"),
            _row(order_id="ORD-B", item="Kurti", qty="1", total_bdt="1450"),
            _row(order_id="ORD-C", item="Kurti", qty="1", total_bdt="9000"),
        ]
        report = clean_orders(rows, "sha")
        assert report.undecided_count == 3
        assert all(
            decision.reason is CleaningReason.INCONSISTENT_UNIT_PRICE
            for decision in report.decisions
        )
        assert len(report.stored_orders) == 0

    def test_rejection_outranks_quarantine(self) -> None:
        report = clean_orders([_row(total_bdt="-5", status="")], "sha")
        assert report.rejected_count == 1
        assert report.decisions[0].reason is CleaningReason.NEGATIVE_TOTAL

    def test_clean_row_carries_no_changes(self) -> None:
        report = clean_orders([_row()], "sha")
        assert report.decisions[0].changes == ()


class TestAccounting:
    def test_bucket_counts_equal_the_raw_row_count(self) -> None:
        rows = [
            _row(),
            _row(order_id="ORD-9001", total_bdt="-1"),
            _row(order_id="ORD-9002", status=""),
            dict(_row(order_id="ORD-9000")),
        ]
        report = clean_orders(rows, "sha")
        assert (
            report.fixed_count + report.rejected_count + report.undecided_count
            == report.raw_row_count
        )

    def test_stored_orders_exclude_rejected_and_deduplicated(self) -> None:
        rows = [
            _row(),
            _row(order_id="ORD-9001", total_bdt="-1"),
            dict(_row()),
        ]
        report = clean_orders(rows, "sha")
        assert len(report.stored_orders) == 1

    def test_report_render_is_deterministic(self) -> None:
        rows = [_row(), _row(order_id="ORD-9002", status="")]
        first = render_report_markdown(clean_orders(rows, "sha"))
        second = render_report_markdown(clean_orders(rows, "sha"))
        assert first == second
        assert "Accounting check" in first


class TestConflictAndReasonAccumulation:
    def test_same_order_conflicting_payload_quarantines_and_records_both(
        self,
    ) -> None:
        rows = [
            _row(order_id="ORD-CONFLICT", total_bdt="1000"),
            _row(order_id="ORD-CONFLICT", total_bdt="2000"),
        ]
        report = clean_orders(rows, "sha")
        assert report.undecided_count == 2
        assert all(
            decision.reason is CleaningReason.CONFLICTING_PAYLOAD
            for decision in report.decisions
        )
        stored = report.stored_orders
        assert len(stored) == 1
        assert stored[0].status.value == "unknown"
        assert len(stored[0].quality_flags.conflict_payloads) == 2
        totals = {
            payload["total_bdt"]
            for payload in stored[0].quality_flags.conflict_payloads
        }
        assert totals == {"1000", "2000"}

    def test_explicit_unknown_status_is_quarantined(self) -> None:
        report = clean_orders([_row(status="unknown")], "sha")
        assert report.undecided_count == 1
        assert report.decisions[0].reason is CleaningReason.UNKNOWN_STATUS_VALUE

    def test_multiple_quarantine_reasons_are_all_recorded(self) -> None:
        report = clean_orders([_row(total_bdt="0", status="", item="")], "sha")
        decision = report.decisions[0]
        assert decision.reason is CleaningReason.ZERO_TOTAL
        assert set(decision.reasons) == {
            CleaningReason.ZERO_TOTAL,
            CleaningReason.MISSING_STATUS,
            CleaningReason.MISSING_ITEM,
        }
        assert decision.order is not None
        assert set(decision.order.quality_flags.additional_reasons) == {
            CleaningReason.MISSING_STATUS,
            CleaningReason.MISSING_ITEM,
        }

    def test_unit_price_quarantine_preserves_prior_reason(self) -> None:
        rows = [
            _row(order_id="ORD-P1", item="Kurti", qty="2", total_bdt="2900"),
            _row(order_id="ORD-P2", item="Kurti", qty="1", total_bdt="1450", status=""),
            _row(order_id="ORD-P3", item="Kurti", qty="1", total_bdt="9000"),
        ]
        report = clean_orders(rows, "sha")
        second = report.decisions[1]
        assert second.reason is CleaningReason.MISSING_STATUS
        assert CleaningReason.INCONSISTENT_UNIT_PRICE in second.reasons

    def test_conflict_quarantine_preserves_prior_reasons(self) -> None:
        rows = [
            _row(order_id="ORD-CONFLICT-2", total_bdt="0"),
            _row(order_id="ORD-CONFLICT-2", total_bdt="1500", status=""),
        ]
        report = clean_orders(rows, "sha")
        assert all(
            decision.reason is CleaningReason.CONFLICTING_PAYLOAD
            for decision in report.decisions
        )
        assert CleaningReason.ZERO_TOTAL in report.decisions[0].reasons
        assert CleaningReason.MISSING_STATUS in report.decisions[1].reasons
        stored = report.stored_orders
        assert len(stored) == 1
        assert CleaningReason.ZERO_TOTAL in (
            stored[0].quality_flags.quarantine_reason,
            *stored[0].quality_flags.additional_reasons,
        )
