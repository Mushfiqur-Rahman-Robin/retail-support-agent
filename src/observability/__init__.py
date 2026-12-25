"""Observability package: logs, spans, KPI rows, masking (OBS-1, ED-36).

Every log line, span, KPI row and exported record is produced through this
module so masking, schema fields and exporter configuration stay in one
place. Feature modules never configure structlog or OpenTelemetry directly.
"""

from src.observability.kpi import (
    KpiMessageRecord,
    KpiWriter,
    build_kpi_record,
)
from src.observability.logging import (
    bind_request_context,
    clear_log_context,
    configure_logging,
    get_logger,
    shutdown_logging,
)
from src.observability.masking import (
    MESSAGE_EXPORT_MAX_CHARS,
    mask_phone,
    mask_phone_in_text,
    sanitize_record,
    sanitize_value,
    truncate_text,
)
from src.observability.telemetry import (
    MessageTelemetry,
    get_current_telemetry,
    observe_stage,
    telemetry_session,
)
from src.observability.tracing import (
    SpanName,
    configure_tracing,
    observe_span,
    set_span_attributes,
    shutdown_tracing,
)

__all__ = [
    "MESSAGE_EXPORT_MAX_CHARS",
    "KpiMessageRecord",
    "KpiWriter",
    "MessageTelemetry",
    "SpanName",
    "bind_request_context",
    "build_kpi_record",
    "clear_log_context",
    "configure_logging",
    "configure_tracing",
    "get_current_telemetry",
    "get_logger",
    "mask_phone",
    "mask_phone_in_text",
    "observe_span",
    "observe_stage",
    "sanitize_record",
    "sanitize_value",
    "set_span_attributes",
    "shutdown_logging",
    "shutdown_observability",
    "shutdown_tracing",
    "telemetry_session",
    "truncate_text",
]


def shutdown_observability() -> None:
    """Flush and close both OTLP exporters at application shutdown."""
    shutdown_tracing()
    shutdown_logging()
