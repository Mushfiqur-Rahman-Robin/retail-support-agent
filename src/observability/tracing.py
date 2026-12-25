"""OpenTelemetry tracing setup and span helpers (SPEC Section 15.2, ED-36).

The endpoint from Settings is optional. When unset, observe_span is a true
no-op locally and logs still flow. When set, spans export over OTLP HTTP to
the same base endpoint used by the Logfire attach. Span attributes are
sanitized so no raw phone number, message content or secret ever leaves the
process.
"""

from collections.abc import Generator, Iterable, Mapping
from contextlib import contextmanager
from enum import StrEnum
from typing import cast

from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import (
    BatchSpanProcessor,
    SimpleSpanProcessor,
    SpanExporter,
)
from opentelemetry.trace import Span, Tracer

from src.config import Settings
from src.observability.masking import sanitize_record, sanitize_value
from src.observability.otlp import (
    OTEL_EXPORT_TIMEOUT_S,
    OTLP_TRACES_PATH,
    otlp_signal_endpoint,
    parse_otlp_headers,
)

SERVICE_NAME: str = "retail-support-agent"


class SpanName(StrEnum):
    """The span vocabulary of SPEC Section 15.2."""

    WEBHOOK_RECEIVE = "webhook.receive"
    GUARDRAIL_INPUT = "guardrail.input"
    CONVERSATION_ORDER = "conversation.order"
    IDENTITY_RESOLVE = "identity.resolve"
    LLM_LANGUAGE = "llm.language"
    LLM_INTENT = "llm.intent"
    LLM_COMPOSER = "llm.composer"
    LLM_GUARDRAIL = "llm.guardrail"
    HANDLER_LOOKUP = "handler.lookup"
    HANDLER_CANCEL = "handler.cancel"
    HANDLER_ADDRESS = "handler.address"
    HANDLER_REFUND = "handler.refund"
    HANDLER_HANDOVER = "handler.handover"
    OUTBOX_ENQUEUE = "outbox.enqueue"
    PROVIDER_CALL = "provider.call"
    GUARDRAIL_OUTPUT = "guardrail.output"
    AUDIT_WRITE = "audit.write"
    REPLY_SEND = "reply.send"


_tracer: Tracer | None = None
_tracer_provider: TracerProvider | None = None


def configure_tracing(
    settings: Settings,
    span_exporter: SpanExporter | None = None,
) -> Tracer | None:
    """Configure the OTLP tracer provider when an endpoint or exporter exists."""
    global _tracer, _tracer_provider
    shutdown_tracing()
    if span_exporter is None and not settings.otel_exporter_otlp_endpoint:
        return None
    resource = Resource.create(
        {
            "service.name": SERVICE_NAME,
            "service.version": settings.app_revision,
        }
    )
    provider = TracerProvider(resource=resource)
    if span_exporter is not None:
        provider.add_span_processor(SimpleSpanProcessor(span_exporter))
    else:
        exporter = OTLPSpanExporter(
            endpoint=otlp_signal_endpoint(
                settings.otel_exporter_otlp_endpoint, OTLP_TRACES_PATH
            ),
            headers=parse_otlp_headers(settings),
            timeout=OTEL_EXPORT_TIMEOUT_S,
        )
        provider.add_span_processor(BatchSpanProcessor(exporter))
    _tracer_provider = provider
    _tracer = provider.get_tracer(SERVICE_NAME)
    return _tracer


def shutdown_tracing() -> None:
    """Flush and dispose the active tracer provider."""
    global _tracer, _tracer_provider
    if _tracer_provider is not None:
        _tracer_provider.force_flush()
        _tracer_provider.shutdown()
        _tracer_provider = None
    _tracer = None


def _otel_attribute(
    value: object,
) -> str | bool | int | float | list[str | bool | int | float] | None:
    """Coerce sanitized span attributes to OTel supported types."""
    if isinstance(value, (str, bool, int, float)):
        return value
    if isinstance(value, (list, tuple)):
        items = list(cast(Iterable[object], value))
        if all(isinstance(item, (str, bool, int, float)) for item in items):
            return cast(list[str | bool | int | float], items)
        return str(sanitize_value(str(items)[:200]))
    sanitized = sanitize_value(str(value))
    return str(sanitized)


def _sanitized_attributes(
    attributes: Mapping[str, object] | None,
) -> dict[str, str | bool | int | float | list[str | bool | int | float] | None]:
    """Sanitize attributes before attaching them to a span."""
    if not attributes:
        return {}
    return {
        key: _otel_attribute(value)
        for key, value in sanitize_record(dict(attributes)).items()
    }


@contextmanager
def observe_span(
    name: SpanName | str,
    attributes: Mapping[str, object] | None = None,
) -> Generator[Span | None]:
    """Open one span when tracing is active; otherwise yield None (no-op)."""
    if _tracer is None:
        yield None
        return
    with _tracer.start_as_current_span(
        str(name), attributes=_sanitized_attributes(attributes)
    ) as span:
        yield span


def set_span_attributes(**attributes: object) -> None:
    """Attach sanitized attributes to the active span when one is recording."""
    span = trace.get_current_span()
    if not getattr(span, "is_recording", lambda: False)():
        return
    cleaned = _sanitized_attributes(attributes)
    for key, value in cleaned.items():
        span.set_attribute(key, value)
