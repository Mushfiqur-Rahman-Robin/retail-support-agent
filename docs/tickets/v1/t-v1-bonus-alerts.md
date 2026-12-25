# t-v1-bonus-alerts: Analytics alerts increment (BON-1)

Phase: Stretch (complete)

## Source
- PRD: bonus item 3 (alerts part), ED-14
- Gated: only when the core is deployed, evaluated, load tested, with time left.

## Goal
Configurable thresholds with a visible warning state on the analytics page and structured alert log lines.

## Subtickets

- [x] Threshold config: error rate, cost per message, pending approval age. Evidence: Settings alert_error_rate_threshold 0.05, alert_cost_per_message_usd 0.005, alert_pending_approval_age_seconds 3600, .env.example placeholders, src/observability/alerts.py evaluate_alerts, tests/unit/test_alerts.py, tests/unit/test_config.py defaults
- [x] Page warning state and alert log lines. Evidence: src/observability/analytics.py attaches AlertItem lists to brand and total metrics, logger.warning analytics.alert emits structured lines, frontend/templates/analytics.html renders Warning banners with data-alert-code, frontend/static/style.css warning styles, tests/integration/test_analytics.py page assertion
- [x] Tests for threshold crossings. Evidence: tests/unit/test_alerts.py no-alert, all three crossings, log capture and zero-message cases, tests/integration/test_analytics.py default error-rate alert, configured cost plus pending-age thresholds and tenant scoped total duplicate suppression, ED-51
- [x] Error rate counts user visible errors only (amended ED-51, ED-57): error outcomes, failed refunds and held refunds count, transparent provider failover and deterministic template fallback stay in failures_by_kind and fallback_usage_rate, bounded at 1.0. Evidence: src/observability/analytics.py ERROR_EVENT_COUNT_SQL, tests/integration/test_analytics.py::TestAnalyticsSummary::test_summary_aggregates_match_seeded_rows_and_percentiles, ::test_error_rate_counts_user_visible_errors_not_degraded_model_calls and ::test_error_rate_counts_failed_refund_and_held_refund_in_isolation

## Definition of Done
- [x] All subticket checkboxes checked with evidence
- [x] Core unharmed, gates still green
