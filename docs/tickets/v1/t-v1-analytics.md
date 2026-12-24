# t-v1-analytics: Audit wiring and analytics page (ANL-1)

Phase: Day 2 (pending)

## Source
- PRD: FR-18, FR-22, FR-23, R5
- SPEC: Sections 4.18, 15, 7

## Goal
Complete audit and KPI wiring for every path, the staff analytics page and summary API, and the provenance endpoints.

## Subtickets

- [ ] Audit writes on every decision, money transition, staff action, login, policy publish (same transaction).
- [ ] Provenance endpoints: GET /api/v1/refunds/{id}/provenance, GET /api/v1/decisions/{id}/audit (viewer+).
- [ ] Analytics summary API: per tenant and total aggregates per SPEC 15.3 (latency percentiles, cost, spend by model, monthly projection, failures, approvals with age, cache hit rate, fallback usage).
- [ ] Per customer drilldown (admin).
- [ ] Analytics page (Jinja2): per brand cards and total, no alerting in v1 (ED-14).
- [ ] Tests: aggregates math on seeded KPI rows, percentile correctness, role gates, provenance completeness for a refund chain.

## Out of scope
- Alerts (bonus, ED-14). Grafana (ED-12).

## Edge cases
- Empty windows return zeros, not errors.
- Monthly projection uses the trailing 7 day run rate (SPEC 15.3).

## Verification
- [ ] pytest green on aggregates and provenance.
- [ ] Page renders with seeded data.

## Definition of Done
- [ ] All subticket checkboxes checked with evidence
- [ ] Any reply or refund can be explained from its audit chain
