# t-v1-observability: Logging, tracing, KPIs (OBS-1)

Phase: Day 1 (complete)

## Source
- PRD: FR-23, U-07, ED-36
- SPEC: Section 15

## Goal
Structured logs, OpenTelemetry spans, KPI and usage writers, masking, and the Logfire attach point, all behind the observability module.

## Subtickets

- [x] structlog JSON config with required fields (ts, level, event, request_id, tenant, phone_masked, decision_id), no secrets, masked phones. (src/observability/logging.py with the shared ProcessorFormatter chain, required-field defaults, sanitizer and OTLP log processor, tests/unit/test_observability.py::TestStructuredLogging, tests/integration/test_observability.py::TestRequestLogging)
- [x] OTel tracer with the span chain of ARCHITECTURE Section 5, OTLP exporter from config, service name retail-support-agent. (src/observability/tracing.py SpanName vocabulary, no-op when OTEL_EXPORTER_OTLP_ENDPOINT is unset, api/main.py and supervisor.py span wiring, tests/unit/test_observability.py::TestTracing, tests/integration/test_observability.py::TestTracingIntegration)
- [x] kpi_messages writer per event with stages, actions, flags, cost, llm_usage writer (LLM-1 provides the numbers). (src/observability/kpi.py KpiWriter in the decision transaction, src/infrastructure/usage_repository.py record_pending_usage flushing buffered llm_usage rows with decision_id and all call outcomes, MessageTelemetry in src/observability/telemetry.py, tests/integration/test_observability.py::TestKpiMessages, ::TestUsageRowsAndMetrics)
- [x] Masking utilities: phone masking, message text truncation for exports, full fidelity stays in the audit store. (src/observability/masking.py mask_phone, mask_phone_in_text, truncate_text, sanitize_record, tests/unit/test_observability.py::TestMasking)
- [x] Logfire attach: config driven structlog processor, imports isolated in src/observability (ED-36). (no Logfire SDK, the OTLP log processor forwards masked events to OTEL_EXPORTER_OTLP_ENDPOINT/v1/logs with optional OTEL_EXPORTER_OTLP_HEADERS per ED-43, tests/unit/test_observability.py::TestStructuredLogging::test_otlp_log_processor_exports_masked_records, ::TestOtlpConfiguration, RUNBOOK Section 8)
- [x] Tests: log shape, span names, masking, KPI row contents, degradation flags (fallback, cache hit). (tests/unit/test_observability.py 17 passed, tests/integration/test_observability.py 9 passed, including real fallback chain usage rows, failed and timeout retry counts, malformed provider response fallback, cache and fallback flags, unhandled 500 envelope and headers)

## Out of scope
- The analytics API and page (t-v1-analytics).

## Edge cases
- OTLP endpoint unset: spans no-op locally, logs still flow. (tests/unit/test_observability.py::TestTracing::test_no_endpoint_means_noop_spans and ::TestStructuredLogging::test_logging_is_json_when_otlp_endpoint_is_unset)
- Redis or provider outage: degradation flags visible in KPI rows (EC-F-07). (fallback_used and cache_hit persisted and tested at the KpiWriter boundary, provider fallback exercised through the real LlmClient chain)

## Verification
- [x] pytest green on log shape and masking. (full suite 217 collected, 216 passed, 1 honestly skipped real-provider smoke, coverage 91.11 percent at the Day 1 completion run)
- [x] A request produces the full span chain in a test exporter. (webhook.receive, conversation.order, guardrail.input, identity.resolve, llm.language, llm.intent, handler.lookup, llm.composer, guardrail.output, audit.write, reply.send in tests/integration/test_observability.py::TestTracingIntegration)

## Definition of Done
- [x] All subticket checkboxes checked with evidence
- [x] No unmasked phone in any log or span assertion (tests assert the raw number is absent from captured logs and finished spans)
