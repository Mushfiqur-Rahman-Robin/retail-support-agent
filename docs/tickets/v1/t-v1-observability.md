# t-v1-observability: Logging, tracing, KPIs (OBS-1)

Phase: Day 1 (pending)

## Source
- PRD: FR-23, U-07, ED-36
- SPEC: Section 15

## Goal
Structured logs, OpenTelemetry spans, KPI and usage writers, masking, and the Logfire attach point, all behind the observability module.

## Subtickets

- [ ] structlog JSON config with required fields (ts, level, event, request_id, tenant, phone_masked, decision_id), no secrets, masked phones.
- [ ] OTel tracer with the span chain of ARCHITECTURE Section 5, OTLP exporter from config, service name retail-support-agent.
- [ ] kpi_messages writer per event with stages, actions, flags, cost, llm_usage writer (LLM-1 provides the numbers).
- [ ] Masking utilities: phone masking, message text truncation for exports, full fidelity stays in the audit store.
- [ ] Logfire attach: config driven structlog processor, imports isolated in src/observability (ED-36).
- [ ] Tests: log shape, span names, masking, KPI row contents, degradation flags (fallback, cache hit).

## Out of scope
- The analytics API and page (t-v1-analytics).

## Edge cases
- OTLP endpoint unset: spans no-op locally, logs still flow.
- Redis or provider outage: degradation flags visible in KPI rows (EC-F-07).

## Verification
- [ ] pytest green on log shape and masking.
- [ ] A request produces the full span chain in a test exporter.

## Definition of Done
- [ ] All subticket checkboxes checked with evidence
- [ ] No unmasked phone in any log or span assertion
