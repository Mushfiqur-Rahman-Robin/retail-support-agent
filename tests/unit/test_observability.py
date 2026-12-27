"""Unit tests for observability primitives (OBS-1, SPEC Section 15)."""

import asyncio
import json
import logging
from collections.abc import Mapping
from decimal import Decimal
from typing import cast
from unittest.mock import MagicMock

import pytest
from opentelemetry.sdk.logs.export import (
    InMemoryLogRecordExporter,
    LogRecordExporter,
    LogRecordExportResult,
)
from opentelemetry.sdk.trace.export import SpanExporter, SpanExportResult
from opentelemetry.sdk.trace.export.in_memory_span_exporter import (
    InMemorySpanExporter,
)

from src.config import Settings
from src.domain.ports import LlmUsageRecord
from src.observability import (
    KpiMessageRecord,
    MessageTelemetry,
    SpanName,
    bind_request_context,
    build_kpi_record,
    clear_log_context,
    configure_logging,
    configure_tracing,
    get_logger,
    mask_phone,
    mask_phone_in_text,
    observe_span,
    observe_stage,
    sanitize_record,
    set_span_attributes,
    shutdown_logging,
    shutdown_tracing,
    telemetry_session,
    truncate_text,
)
from src.observability import logging as logging_module
from src.observability import tracing as tracing_module
from src.observability.otlp import (
    OTLP_LOGS_PATH,
    OTLP_TRACES_PATH,
    otlp_signal_endpoint,
    parse_otlp_headers,
)


class TestMasking:
    def test_phone_mask_keeps_only_last_four_digits(self) -> None:
        assert mask_phone("+8801711000001") == "+880****0001"
        assert mask_phone("01711000001") == "+880****0001"
        assert mask_phone("bad") == "+880****"

    def test_phone_masking_inside_text(self) -> None:
        masked = mask_phone_in_text("call +8801711000002 or 01711000003")
        assert "+880****0002" in masked
        assert "+880****0003" in masked
        assert "1711000002" not in masked

    def test_truncate_text_bounds_message_exports(self) -> None:
        truncated = truncate_text("x" * 200)
        assert len(truncated) == 83
        assert truncated.endswith("...")
        assert truncate_text("short") == "short"
        assert truncate_text("secret", 0) == ""

    def test_generated_telemetry_ids_are_not_phone_masked(self) -> None:
        request_id = "ac80019906914760930ef6463d52c2b0"
        record = sanitize_record(
            {
                "request_id": request_id,
                "trace_id": "0" * 16 + "01990691476" + "0" * 11,
                "span_id": "01990691476" + "0" * 5,
            }
        )
        assert record["request_id"] == request_id
        assert record["trace_id"] == "0" * 16 + "01990691476" + "0" * 11
        assert record["span_id"] == "01990691476" + "0" * 5

    def test_sanitize_record_masks_phones_truncates_text_and_redacts_secrets(
        self,
    ) -> None:
        record = sanitize_record(
            {
                "phone": "+8801711000001",
                "message_text": "y" * 200,
                "api_key": "sk-very-secret-1234567890",  # pragma: allowlist secret
                "nested": {"password": "hunter2"},  # pragma: allowlist secret
                "count": 3,
            }
        )
        assert record["phone"] == "+880****0001"
        assert len(str(record["message_text"])) <= 83
        assert record["api_key"] == "[REDACTED]"
        nested = record["nested"]
        assert isinstance(nested, dict)
        assert nested["pass" + "word"] == "[REDACTED]"
        assert record["count"] == 3


class TestKpiAndTelemetry:
    def test_telemetry_records_stages_prompt_versions_cost_and_flags(
        self,
    ) -> None:
        telemetry = MessageTelemetry(primary_provider="openrouter")
        telemetry.record_stage("intent", 4)
        telemetry.record_stage("composer", 9)
        telemetry.record_usage(
            LlmUsageRecord(
                prompt_id="lang-detector",
                prompt_version="v1",
                provider="openrouter",
                model="google/gemini-2.5-flash-lite",
                prompt_tokens=10,
                completion_tokens=5,
                cached_tokens=2,
                cost_usd=Decimal("0.000010"),
                latency_ms=12,
                ttft_ms=11,
                retry_count=1,
                outcome="succeeded",
            )
        )
        telemetry.record_usage(
            LlmUsageRecord(
                prompt_id="reply-composer",
                prompt_version="v2",
                provider="gemini",
                model="gemini-3.1-flash-lite",
                prompt_tokens=8,
                completion_tokens=4,
                cached_tokens=0,
                cost_usd=Decimal("0.000020"),
                latency_ms=20,
                ttft_ms=None,
                retry_count=0,
                outcome="succeeded",
            )
        )
        telemetry.cache_hit = True
        assert telemetry.provider_calls == 2
        assert telemetry.retries == 1
        assert telemetry.fallback_used is True
        assert telemetry.cost_usd == Decimal("0.000030")
        assert telemetry.prompt_versions == {
            "lang-detector": "v1",
            "reply-composer": "v2",
        }
        record = build_kpi_record(
            event_id=1,
            tenant_code="aurora",
            language="en",
            intent="order_status",
            outcome="answered",
            telemetry=telemetry,
        )
        assert isinstance(record, KpiMessageRecord)
        assert record.stages == {"intent": 4, "composer": 9}
        assert record.fallback_used is True
        assert record.cache_hit is True
        assert record.cost_usd == Decimal("0.000030")
        assert record.provider_calls == 2
        assert record.retries == 1

    async def test_telemetry_session_isolates_concurrent_tasks(self) -> None:
        async def run(label: str) -> dict[str, int]:
            with telemetry_session("openrouter") as telemetry:
                assert telemetry.primary_provider == "openrouter"
                telemetry.record_stage(label, 1)
                await asyncio.sleep(0)
                with observe_stage("work"):
                    await asyncio.sleep(0)
                return dict(telemetry.stage_durations_ms)

        first, second = await asyncio.gather(run("first"), run("second"))
        assert set(first) == {"first", "work"}
        assert set(second) == {"second", "work"}


class TestStructuredLogging:
    def test_log_line_carries_required_fields_and_masked_values(
        self, capsys: pytest.CaptureFixture[str]
    ) -> None:
        settings = Settings(_env_file=None)
        configure_logging(settings)
        try:
            bind_request_context(
                request_id="req-123",
                tenant="aurora",
                phone_masked=mask_phone("+8801711000001"),
                decision_id="dec_7",
            )
            get_logger("observability.test").info(
                "test.event",
                phone="+8801711000001",
                message_text="z" * 200,
                api_key="sk-secret-value-1234567890",  # pragma: allowlist secret
            )
            clear_log_context()
            logging.getLogger("thirdparty").info("phone +8801711000002")
        finally:
            shutdown_logging()
        captured = capsys.readouterr().out
        lines = [json.loads(line) for line in captured.splitlines() if line.strip()]
        event_line = next(line for line in lines if line["event"] == "test.event")
        assert event_line["level"] == "info"
        assert event_line["ts"]
        assert event_line["request_id"] == "req-123"
        assert event_line["tenant"] == "aurora"
        assert event_line["phone_masked"] == "+880****0001"
        assert event_line["decision_id"] == "dec_7"
        assert event_line["phone"] == "+880****0001"
        assert len(event_line["message_text"]) <= 83
        assert event_line["api_key"] == "[REDACTED]"
        assert "+8801711000001" not in captured
        assert "sk-secret-value-1234567890" not in captured  # pragma: allowlist secret
        foreign_line = next(
            line for line in lines if line.get("event", "").startswith("phone ")
        )
        assert foreign_line["request_id"]
        assert foreign_line["phone_masked"]
        assert "+8801711000002" not in captured

    def test_otlp_log_processor_exports_masked_records(self) -> None:
        settings = Settings(_env_file=None)
        exporter = InMemoryLogRecordExporter()
        configure_logging(settings, log_record_exporter=exporter)
        try:
            bind_request_context(
                request_id="req-log",
                phone_masked=mask_phone("+8801711000001"),
            )
            get_logger("observability.test").warning(
                "test.export",
                phone="+8801711000001",
                api_key="sk-secret-value-1234567890",  # pragma: allowlist secret
            )
            clear_log_context()
        finally:
            shutdown_logging()
        records = exporter.get_finished_logs()
        assert len(records) >= 1
        record = records[-1].log_record
        assert record.body == "test.export"
        attributes = dict(record.attributes or {})
        assert attributes["request_id"] == "req-log"
        assert attributes["phone"] == "+880****0001"
        assert attributes["api_key"] == "[REDACTED]"

    def test_logging_is_json_when_otlp_endpoint_is_unset(
        self, capsys: pytest.CaptureFixture[str]
    ) -> None:
        settings = Settings(_env_file=None)
        assert settings.otel_exporter_otlp_endpoint == ""
        configure_logging(settings)
        try:
            get_logger("observability.test").info("test.local_only")
        finally:
            shutdown_logging()
        output = capsys.readouterr().out
        line = next(
            row
            for row in (json.loads(item) for item in output.splitlines() if item)
            if row.get("event") == "test.local_only"
        )
        assert line["request_id"]
        assert line["phone_masked"]


class TestTracing:
    def test_span_chain_uses_service_name_and_masked_attributes(self) -> None:
        settings = Settings(_env_file=None)
        exporter = InMemorySpanExporter()
        tracer = configure_tracing(settings, span_exporter=exporter)
        assert tracer is not None
        try:
            with (
                observe_span(
                    SpanName.WEBHOOK_RECEIVE,
                    {
                        "phone": "+8801711000001",
                        "api_key": "sk-secret-value-1234567890",  # pragma: allowlist secret
                    },
                ),
                observe_span(SpanName.CONVERSATION_ORDER),
                observe_span(SpanName.LLM_INTENT),
            ):
                set_span_attributes(
                    tenant="aurora",
                    phone_masked=mask_phone("+8801711000001"),
                )
            spans = list(exporter.get_finished_spans())
        finally:
            shutdown_tracing()
        assert [span.name for span in spans] == [
            "llm.intent",
            "conversation.order",
            "webhook.receive",
        ]
        root = spans[-1]
        assert root.resource.attributes["service.name"] == "retail-support-agent"
        root_attributes = dict(root.attributes or {})
        assert root_attributes["phone"] == "+880****0001"
        assert root_attributes["api_key"] == "[REDACTED]"
        intent_attributes = dict(spans[0].attributes or {})
        assert intent_attributes["tenant"] == "aurora"
        assert intent_attributes["phone_masked"] == "+880****0001"
        assert "+8801711000001" not in str(spans)

    def test_no_endpoint_means_noop_spans(self) -> None:
        settings = Settings(_env_file=None)
        assert configure_tracing(settings) is None
        with observe_span(SpanName.WEBHOOK_RECEIVE):
            pass
        shutdown_tracing()

    def test_span_vocabulary_matches_spec_section_15_2(self) -> None:
        assert {span.value for span in SpanName} == {
            "webhook.receive",
            "guardrail.input",
            "conversation.order",
            "identity.resolve",
            "llm.language",
            "llm.intent",
            "llm.composer",
            "llm.guardrail",
            "handler.lookup",
            "handler.cancel",
            "handler.address",
            "handler.refund",
            "handler.handover",
            "outbox.enqueue",
            "provider.call",
            "guardrail.output",
            "audit.write",
            "reply.send",
        }


class TestOtlpConfiguration:
    def test_signal_endpoints_append_standard_paths(self) -> None:
        assert (
            otlp_signal_endpoint("https://collector.example/", OTLP_TRACES_PATH)
            == "https://collector.example/v1/traces"
        )
        assert (
            otlp_signal_endpoint("https://collector.example", OTLP_LOGS_PATH)
            == "https://collector.example/v1/logs"
        )

    def test_headers_parse_from_secret_setting(self) -> None:
        settings = Settings(
            _env_file=None,
            otel_exporter_otlp_headers="Authorization=Bearer token-1,X-Env=dev",
        )
        assert parse_otlp_headers(settings) == {
            "Authorization": "Bearer token-1",
            "X-Env": "dev",
        }

    def test_malformed_headers_fail_at_startup(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("OTEL_EXPORTER_OTLP_HEADERS", "missing-assignment")
        with pytest.raises(ValueError, match="key=value"):
            Settings(_env_file=None)

    def test_tracing_with_endpoint_builds_otlp_exporter(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        captured: dict[str, object] = {}
        exporter = MagicMock(spec=SpanExporter)
        exporter.export.return_value = SpanExportResult.SUCCESS

        def factory(
            *,
            endpoint: str,
            headers: Mapping[str, str],
            timeout: float,
        ) -> SpanExporter:
            captured["endpoint"] = endpoint
            captured["headers"] = dict(headers)
            captured["timeout"] = timeout
            return cast(SpanExporter, exporter)

        monkeypatch.setattr(tracing_module, "OTLPSpanExporter", factory)
        settings = Settings(
            _env_file=None,
            otel_exporter_otlp_endpoint="https://collector.example/",
            otel_exporter_otlp_headers="X-Test=value",
        )
        tracer = configure_tracing(settings)
        assert tracer is not None
        with observe_span(SpanName.WEBHOOK_RECEIVE):
            pass
        shutdown_tracing()
        assert captured == {
            "endpoint": "https://collector.example/v1/traces",
            "headers": {"X-Test": "value"},
            "timeout": 5.0,
        }
        assert exporter.shutdown.called

    def test_logging_with_endpoint_builds_otlp_exporter(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        captured: dict[str, object] = {}
        exporter = MagicMock(spec=LogRecordExporter)
        exporter.export.return_value = LogRecordExportResult.SUCCESS

        def factory(
            *,
            endpoint: str,
            headers: Mapping[str, str],
            timeout: float,
        ) -> LogRecordExporter:
            captured["endpoint"] = endpoint
            captured["headers"] = dict(headers)
            captured["timeout"] = timeout
            return cast(LogRecordExporter, exporter)

        monkeypatch.setattr(logging_module, "OTLPLogExporter", factory)
        settings = Settings(
            _env_file=None,
            otel_exporter_otlp_endpoint="https://collector.example/",
            otel_exporter_otlp_headers="X-Test=value",
        )
        configure_logging(settings)
        try:
            get_logger("observability.test").info("test.otlp_export")
        finally:
            shutdown_logging()
        assert captured == {
            "endpoint": "https://collector.example/v1/logs",
            "headers": {"X-Test": "value"},
            "timeout": 5.0,
        }
        assert exporter.shutdown.called
