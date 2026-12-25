"""Configurable analytics threshold alerts (ED-51, BON-1).

Thresholds are typed settings. Crossing a threshold produces a visible
warning model on the analytics page and a structured alert log line; the
evaluator never mutates domain state or moves money.
"""

from dataclasses import dataclass
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field

from src.observability.logging import get_logger

logger = get_logger(__name__)


class AlertCode(StrEnum):
    """The bounded alert conditions evaluated on analytics summaries."""

    ERROR_RATE = "error_rate"
    COST_PER_MESSAGE = "cost_per_message"
    PENDING_APPROVAL_AGE = "pending_approval_age"


class AlertItem(BaseModel):
    """One warning shown on the analytics page and logged structurally."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    code: AlertCode
    scope: str = Field(min_length=1)
    value: float = Field(ge=0)
    threshold: float = Field(ge=0)
    message: str = Field(min_length=1, max_length=240)


@dataclass(frozen=True)
class AlertThresholds:
    """Typed thresholds evaluated for one analytics metric card."""

    error_rate: float
    cost_per_message_usd: float
    pending_approval_age_seconds: int


def evaluate_alerts(
    *,
    scope: str,
    messages: int,
    error_count: int,
    average_cost_per_message_usd: float,
    oldest_pending_age_seconds: int,
    thresholds: AlertThresholds,
) -> list[AlertItem]:
    """Return warnings for crossed thresholds and emit alert log lines."""
    alerts: list[AlertItem] = []
    if messages > 0 and thresholds.error_rate >= 0:
        rate = error_count / messages if messages > 0 else 0.0
        if rate > thresholds.error_rate:
            alerts.append(
                AlertItem(
                    code=AlertCode.ERROR_RATE,
                    scope=scope,
                    value=round(rate, 6),
                    threshold=thresholds.error_rate,
                    message=(
                        f"Error rate {rate:.2%} above threshold "
                        f"{thresholds.error_rate:.2%}."
                    ),
                )
            )
    if average_cost_per_message_usd > thresholds.cost_per_message_usd:
        alerts.append(
            AlertItem(
                code=AlertCode.COST_PER_MESSAGE,
                scope=scope,
                value=round(average_cost_per_message_usd, 6),
                threshold=thresholds.cost_per_message_usd,
                message=(
                    f"Average cost USD {average_cost_per_message_usd:.6f} above "
                    f"threshold USD {thresholds.cost_per_message_usd:.6f}."
                ),
            )
        )
    if oldest_pending_age_seconds > thresholds.pending_approval_age_seconds:
        alerts.append(
            AlertItem(
                code=AlertCode.PENDING_APPROVAL_AGE,
                scope=scope,
                value=float(oldest_pending_age_seconds),
                threshold=float(thresholds.pending_approval_age_seconds),
                message=(
                    f"Oldest pending approval {oldest_pending_age_seconds}s above "
                    f"threshold {thresholds.pending_approval_age_seconds}s."
                ),
            )
        )
    for alert in alerts:
        logger.warning(
            "analytics.alert",
            scope=alert.scope,
            alert=alert.code.value,
            value=alert.value,
            threshold=alert.threshold,
            tenant=alert.scope,
        )
    return alerts
