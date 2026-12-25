"""Unit tests for configurable analytics alerts (ED-51, BON-1)."""

from typing import Any

import pytest

from src.observability import alerts as alerts_module
from src.observability.alerts import AlertCode, AlertThresholds, evaluate_alerts


class _CaptureLogger:
    """Capture structured logger calls without configuring global logging."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def warning(self, event: str, **kwargs: Any) -> None:
        self.calls.append((event, kwargs))


def _thresholds() -> AlertThresholds:
    return AlertThresholds(
        error_rate=0.05,
        cost_per_message_usd=0.005,
        pending_approval_age_seconds=3600,
    )


def test_no_alerts_when_all_values_stay_within_thresholds() -> None:
    assert (
        evaluate_alerts(
            scope="aurora",
            messages=100,
            error_count=2,
            average_cost_per_message_usd=0.001,
            oldest_pending_age_seconds=60,
            thresholds=_thresholds(),
        )
        == []
    )


def test_each_threshold_crossing_returns_warning_and_log_line(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    capture = _CaptureLogger()
    monkeypatch.setattr(alerts_module, "logger", capture)
    alerts = evaluate_alerts(
        scope="aurora",
        messages=10,
        error_count=3,
        average_cost_per_message_usd=0.006,
        oldest_pending_age_seconds=7200,
        thresholds=_thresholds(),
    )
    assert [alert.code for alert in alerts] == [
        AlertCode.ERROR_RATE,
        AlertCode.COST_PER_MESSAGE,
        AlertCode.PENDING_APPROVAL_AGE,
    ]
    assert alerts[0].value == pytest.approx(0.3)
    assert alerts[0].threshold == pytest.approx(0.05)
    assert "Error rate" in alerts[0].message
    assert len(capture.calls) == 3
    assert all(event == "analytics.alert" for event, _ in capture.calls)
    assert {kwargs["alert"] for _, kwargs in capture.calls} == {
        "error_rate",
        "cost_per_message",
        "pending_approval_age",
    }
    assert all(kwargs["scope"] == "aurora" for _, kwargs in capture.calls)


def test_zero_messages_skips_error_rate_alert() -> None:
    alerts = evaluate_alerts(
        scope="total",
        messages=0,
        error_count=0,
        average_cost_per_message_usd=0.0,
        oldest_pending_age_seconds=0,
        thresholds=_thresholds(),
    )
    assert alerts == []
