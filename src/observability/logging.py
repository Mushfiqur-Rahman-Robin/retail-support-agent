"""Structured JSON logging configuration (SPEC Section 15.1, ED-36).

structlog renders JSON to stdout through the standard library root logger so
every third party log line follows the same masked schema. The required
fields ts, level, event, request_id and phone_masked are always present,
tenant and decision_id appear whenever they are bound, and the sanitizer
masks phone numbers, truncates message content and redacts secrets before a
line is rendered or forwarded to OTLP logs.
"""

import json
import logging
import sys
from contextvars import ContextVar
from typing import Any, cast

import structlog
from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.log_exporter import OTLPLogExporter
from opentelemetry.sdk.logs import LoggerProvider
from opentelemetry.sdk.logs.export import (
    BatchLogRecordProcessor,
    LogRecordExporter,
    SimpleLogRecordProcessor,
)
from opentelemetry.sdk.resources import Resource

from src.config import Settings
from src.observability.masking import (
    sanitize_record,
    sanitize_value,
)
from src.observability.otlp import (
    OTEL_EXPORT_TIMEOUT_S,
    OTLP_LOGS_PATH,
    otlp_signal_endpoint,
    parse_otlp_headers,
)

NO_REQUEST_ID: str = "no-request"
NO_PHONE_MASK: str = "none"
SKIPPED_OTEL_LOGGER_PREFIXES: tuple[str, ...] = (
    "opentelemetry",
    "urllib3",
    "requests",
    "httpx",
)

_otel_logger: Any = None
_otel_log_provider: LoggerProvider | None = None
_root_log_handler: logging.Handler | None = None
_forwarding_otel: ContextVar[bool] = ContextVar("forwarding_otel_log", default=False)


def _trace_context_processor(
    _logger: object, _method_name: str, event_dict: dict[str, Any]
) -> dict[str, Any]:
    """Attach the active OpenTelemetry trace and span ids when present."""
    span = trace.get_current_span()
    span_context = span.get_span_context()
    if span_context.trace_id:
        event_dict["trace_id"] = f"{span_context.trace_id:032x}"
        event_dict["span_id"] = f"{span_context.span_id:016x}"
    return event_dict


def _required_fields_processor(
    _logger: object, _method_name: str, event_dict: dict[str, Any]
) -> dict[str, Any]:
    """Guarantee the required log schema keys are present on every line."""
    event_dict.setdefault("event", "log")
    event_dict.setdefault("request_id", NO_REQUEST_ID)
    event_dict.setdefault("phone_masked", NO_PHONE_MASK)
    return event_dict


def _sanitize_processor(
    _logger: object, _method_name: str, event_dict: dict[str, Any]
) -> dict[str, Any]:
    """Mask phones, truncate content and redact secrets before rendering."""
    return cast(dict[str, Any], sanitize_record(event_dict))


def _otel_attribute_value(
    value: object,
) -> str | bool | int | float | list[str | bool | int | float]:
    """Coerce a sanitized value into an OTLP log attribute scalar or list."""
    if isinstance(value, (str, bool, int, float)):
        return value
    if isinstance(value, (list, tuple)):
        items = list(cast(tuple[object, ...] | list[object], value))
        if all(isinstance(item, (str, bool, int, float)) for item in items):
            return cast(list[str | bool | int | float], items)
        return str(sanitize_value(json.dumps(items, ensure_ascii=False)))
    if value is None:
        return "null"
    return str(sanitize_value(str(value)))


def _forward_to_otel_logs(
    logger: object, _method_name: str, event_dict: dict[str, Any]
) -> dict[str, Any]:
    """Emit the sanitized log event as an OTLP log record when configured.

    The Logfire attach is configuration driven: when
    OTEL_EXPORTER_OTLP_ENDPOINT is set this processor exports the masked log
    event through the standard OTLP logs endpoint (ED-36). Exporters' own
    loggers are skipped to prevent recursive export loops.
    """
    if _otel_logger is None or _forwarding_otel.get():
        return event_dict
    logger_name = str(event_dict.get("logger", ""))
    object_name = str(getattr(logger, "name", ""))
    if logger_name.startswith(SKIPPED_OTEL_LOGGER_PREFIXES) or object_name.startswith(
        SKIPPED_OTEL_LOGGER_PREFIXES
    ):
        return event_dict
    attributes: dict[str, str | bool | int | float | list[str | bool | int | float]] = {
        key: _otel_attribute_value(value)
        for key, value in event_dict.items()
        if key != "event"
    }
    token = _forwarding_otel.set(True)
    try:
        _otel_logger.emit(
            body=str(event_dict.get("event", "")),
            severity_text=str(event_dict.get("level", "info")).upper(),
            attributes=cast(Any, attributes),
        )
    finally:
        _forwarding_otel.reset(token)
    return event_dict


def _shared_processors() -> list[Any]:
    """Build the ordered pre chain shared by structlog and stdlib logs."""
    return [
        structlog.contextvars.merge_contextvars,
        structlog.stdlib.add_log_level,
        structlog.stdlib.add_logger_name,
        structlog.processors.TimeStamper(fmt="iso", utc=True, key="ts"),
        _trace_context_processor,
        _required_fields_processor,
        structlog.processors.format_exc_info,
        _sanitize_processor,
        _forward_to_otel_logs,
    ]


def _build_otel_log_provider(
    settings: Settings,
    log_record_exporter: LogRecordExporter | None,
) -> tuple[LoggerProvider, Any] | None:
    """Create the OTLP log exporter/provider when configured or injected."""
    if log_record_exporter is None and not settings.otel_exporter_otlp_endpoint:
        return None
    resource = Resource.create(
        {
            "service.name": "retail-support-agent",
            "service.version": settings.app_revision,
        }
    )
    provider = LoggerProvider(resource=resource)
    if log_record_exporter is not None:
        provider.add_log_record_processor(SimpleLogRecordProcessor(log_record_exporter))
    else:
        exporter = OTLPLogExporter(
            endpoint=otlp_signal_endpoint(
                settings.otel_exporter_otlp_endpoint, OTLP_LOGS_PATH
            ),
            headers=parse_otlp_headers(settings),
            timeout=OTEL_EXPORT_TIMEOUT_S,
        )
        provider.add_log_record_processor(BatchLogRecordProcessor(exporter))
    return provider, provider.get_logger("retail-support-agent")


def configure_logging(
    settings: Settings,
    log_record_exporter: LogRecordExporter | None = None,
) -> None:
    """Configure structlog JSON output and optional OTLP log export once."""
    global _otel_logger, _otel_log_provider, _root_log_handler
    if _otel_log_provider is not None:
        _otel_log_provider.shutdown()
        _otel_log_provider = None
        _otel_logger = None
    built = _build_otel_log_provider(settings, log_record_exporter)
    if built is not None:
        _otel_log_provider, _otel_logger = built

    processors = _shared_processors()
    formatter = structlog.stdlib.ProcessorFormatter(
        foreign_pre_chain=processors,
        processors=[
            structlog.stdlib.ProcessorFormatter.remove_processors_meta,
            structlog.processors.JSONRenderer(ensure_ascii=False),
        ],
    )
    root_logger = logging.getLogger()
    if _root_log_handler is not None:
        root_logger.removeHandler(_root_log_handler)
        _root_log_handler.close()
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(formatter)
    root_logger.addHandler(handler)
    root_logger.setLevel(logging.DEBUG if settings.debug else logging.INFO)
    _root_log_handler = handler
    for logger_name in ("uvicorn", "uvicorn.error"):
        uv_logger = logging.getLogger(logger_name)
        uv_logger.handlers.clear()
        uv_logger.propagate = True
        uv_logger.setLevel(logging.DEBUG if settings.debug else logging.INFO)
    access_logger = logging.getLogger("uvicorn.access")
    access_logger.handlers.clear()
    access_logger.propagate = True
    access_logger.setLevel(logging.WARNING)
    structlog.configure(
        processors=[
            *processors,
            structlog.stdlib.ProcessorFormatter.wrap_for_formatter,
        ],
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.stdlib.BoundLogger,
        cache_logger_on_first_use=False,
    )


def shutdown_logging() -> None:
    """Flush and stop the OTLP log provider and remove the root handler."""
    global _otel_logger, _otel_log_provider, _root_log_handler
    if _otel_log_provider is not None:
        _otel_log_provider.force_flush()
        _otel_log_provider.shutdown()
        _otel_log_provider = None
        _otel_logger = None
    if _root_log_handler is not None:
        logging.getLogger().removeHandler(_root_log_handler)
        _root_log_handler.close()
        _root_log_handler = None


def get_logger(name: str | None = None) -> Any:  # noqa: ANN401 - structlog lazy proxy
    """Central logger factory; every module obtains loggers through here."""
    return structlog.get_logger(name)


def bind_request_context(**fields: object) -> None:
    """Bind sanitized request context fields into the structlog context."""
    sanitized = sanitize_record(dict(fields))
    structlog.contextvars.bind_contextvars(**sanitized)


def clear_log_context() -> None:
    """Clear bound request context at the end of a request."""
    structlog.contextvars.clear_contextvars()
