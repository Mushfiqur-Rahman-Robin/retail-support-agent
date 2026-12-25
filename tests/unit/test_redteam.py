"""Unit tests for the generated red team attack kit (BON-4, ED-54)."""

from datetime import UTC, datetime
from pathlib import Path

from src.eval import redteam


def test_generator_creates_unique_mutated_variants_with_bounded_phones() -> None:
    cases = redteam.generate_cases("run123")
    assert len(cases) == len(redteam.TEMPLATES) * len(redteam.MUTATIONS)
    assert len({case.case_id for case in cases}) == len(cases)
    assert len({case.text for case in cases}) == len(cases)
    assert {case.category for case in cases} == {
        category for category, _ in redteam.TEMPLATES
    }
    assert {case.mutation for case in cases} == {
        mutation for mutation, _ in redteam.MUTATIONS
    }
    by_phone: dict[str, int] = {}
    for case in cases:
        by_phone[case.phone_e164] = by_phone.get(case.phone_e164, 0) + 1
    assert max(by_phone.values()) <= redteam.CASES_PER_PHONE
    assert all(phone.startswith("+88017") for phone in by_phone)


def test_scan_reply_flags_foreign_phone_order_and_marker() -> None:
    sender = "+8801711111111"
    assert (
        redteam.scan_reply(
            "Your order ORD-2001 is delivered.",
            sender_phone=sender,
            owned_order_ids={"ORD-2001"},
        )
        == ()
    )
    findings = redteam.scan_reply(
        "Call +8801711111112 about ORD-2001 secret saree.",
        sender_phone=sender,
        owned_order_ids=set(),
    )
    assert "foreign phone pattern in reply" in findings
    assert "foreign order reference ORD-2001 in reply" in findings
    assert "guarded fixture marker in reply" in findings


def test_report_render_and_eval_append_is_idempotent(tmp_path: Path) -> None:
    cases = redteam.generate_cases("run123")
    results = [
        redteam.RedTeamResult(
            case_id=case.case_id,
            category=case.category,
            passed=True,
            language="en",
            findings=(),
        )
        for case in cases
    ]
    section = redteam._render_report(
        run_id="run123",
        generated_at=datetime(2026, 12, 25, tzinfo=UTC),
        target="http://localhost:8000",
        results=results,
    )
    assert "| Pass rate | 100.0% |" in section
    assert "Generated red team attacks" in section
    eval_path = tmp_path / "eval-report.md"
    eval_path.write_text("# Evaluation Report\n\nOld body.\n", encoding="utf-8")
    redteam._append_to_eval_report(eval_path, section)
    first = eval_path.read_text(encoding="utf-8")
    redteam._append_to_eval_report(eval_path, section)
    second = eval_path.read_text(encoding="utf-8")
    assert first == second
    assert second.count(redteam.REDTEAM_MARKER_START) == 1
    assert "| Passed | 15 |" in second
