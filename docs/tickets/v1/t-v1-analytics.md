# t-v1-analytics: Audit wiring and analytics page (ANL-1)

Phase: Day 2 (complete)

## Source
- PRD: FR-19, FR-23, FR-24, R5
- SPEC: Sections 4.18, 15, 7

## Goal
Complete audit and KPI wiring for every path, the staff analytics page and summary API, and the provenance endpoints.

## Subtickets

- [x] Audit writes on every decision, money transition, staff action, login, policy publish (same transaction). Evidence: src/agents/supervisor.py, src/infrastructure/audit_repository.py, staff and policy audit tests
- [x] Provenance endpoints: GET /api/v1/refunds/{id}/provenance, GET /api/v1/decisions/{id}/audit (viewer+). Evidence: src/api/analytics_routes.py, src/observability/analytics.py, tests/integration/test_analytics.py::TestProvenanceAndDecisionAudit
- [x] Human readable refund provenance page at /approvals/{id}/provenance for viewer+ with tenant scoping and audited not found behavior, keeping the JSON API for automation (ED-58). Evidence: src/api/page_routes.py provenance_page, frontend/templates/provenance.html, frontend/templates/approvals.html provenance links, tests/integration/test_analytics.py::TestProvenanceAndDecisionAudit::test_provenance_page_renders_the_chain_and_is_scoped
- [x] Analytics summary API: per tenant and total aggregates per SPEC 15.3 (latency percentiles, cost, spend by model, monthly projection, failures, approvals with age, cache hit rate, fallback usage). Evidence: src/api/analytics_routes.py, src/observability/analytics.py, tests/integration/test_analytics.py::TestAnalyticsSummary. global ingestion report is restricted to group-scope staff, brand-scoped staff receive 403 on the API and no global rows on the page
- [x] Per customer drilldown (admin). Evidence: src/observability/analytics.py, tests/integration/test_analytics.py::TestCustomerDrilldown
- [x] Analytics page (Jinja2): per brand cards and total, ingestion report only for group-scope staff, no alerting in v1 (ED-14). Evidence: frontend/templates/analytics.html, src/api/page_routes.py, tests/integration/test_analytics.py::TestAnalyticsPage
- [x] Tests: aggregates math on seeded KPI rows, percentile correctness, role gates, provenance completeness for a refund chain. Evidence: tests/integration/test_analytics.py (13 tests)
- [x] Verdict-first analytics summary and admin-only customer lookup panel backed by the existing tenant-scoped analytics API (ED-59). Evidence: frontend/templates/analytics.html verdict banner, src/api/page_routes.py ms/usd formatting filters, frontend/static/app.js setupCustomerLookup and renderCustomerLookup, tests/integration/test_analytics.py page tests

## Out of scope
- Alerts (bonus, ED-14). Grafana (ED-12).

## Edge cases
- Empty windows return zeros, not errors.
- Monthly projection uses the trailing 7 day run rate (SPEC 15.3).

## Verification
- [x] pytest green on aggregates and provenance. Evidence: pytest tests/integration/test_analytics.py passed
- [x] Page renders with seeded data. Evidence: tests/integration/test_analytics.py::TestAnalyticsPage::test_analytics_page_requires_session_and_renders_cards_and_ingestion

## Definition of Done
- [x] All subticket checkboxes checked with evidence. Every box ticked with the files and tests above
- [x] Any reply or refund can be explained from its audit chain Evidence: provenance and decision audit endpoint tests with complete refund chain
