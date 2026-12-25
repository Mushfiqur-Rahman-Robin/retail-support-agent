# t-v1-cache-limits: Semantic cache, dedup marker, rate limits (CCH-1)

Phase: Day 2 (complete)

## Source
- PRD: U-03, U-04, ED-32, ED-33, EC-C-07, EC-F-07
- SPEC: Section 13

## Goal
Redis roles with degradation that never breaks flows: semantic cache for generic policy answers, a fast dedup marker under the database authority, and per phone rate limits.

## Subtickets

- [x] Semantic cache: tenant and policy version namespaced keys, embedding lookup via the adapter, cosine threshold 0.93, TTL 24h, cap 1000 per tenant. Evidence: src/cache/semantic_cache.py, tests/integration/test_cache_limits.py::TestSemanticCacheRedis
- [x] Never cache personalized content: phone, order id, refund state, conversation state (EC-Y-19). Evidence: src/cache/semantic_cache.py, tests/unit/test_cache_limits.py::TestCacheableContent, tests/integration/test_cache_limits.py::test_personalized_content_never_stored
- [x] Cache hit recorded on the KPI row, bypass flag for tests. Evidence: src/agents/supervisor.py cache hit telemetry, tests/integration/test_actions.py::test_policy_question_cache_hit_sets_kpi_cache_flag_and_invalidation
- [x] Policy bump invalidates the tenant namespace (ED-32, EC-C-07). Evidence: src/cache/semantic_cache.py invalidate_tenant, tests/integration/test_cache_limits.py::test_invalidate_tenant_makes_entries_unreachable
- [x] Dedup marker: short TTL pre-check, database unique constraint remains the authority (EC-M-02). Evidence: src/cache/dedup_marker.py, tests/integration/test_cache_limits.py::TestRedisMarkerAndLimiter, tests/integration/test_webhook.py concurrent dedup race
- [x] Rate limiter: token bucket 30 per hour burst 5, 429 with the rate_limited code and a polite templated note (EC-S-03, EC-S-06). Evidence: src/cache/rate_limit.py, src/api/main.py, tests/integration/test_cache_limits.py::TestRateLimitApi
- [x] Degradation: Redis unavailable means cache bypass, db dedup authority, conservative in-process limiter (EC-F-07). Evidence: src/cache, tests/unit/test_cache_limits.py::TestDegradation, tests/integration/test_cache_limits.py::test_embedding_failure_degrades_to_miss
- [x] Tests: cache hit and miss, threshold boundary, invalidation, personalized bypass, rate limit trip, degradation paths. Evidence: tests/unit/test_cache_limits.py, tests/integration/test_cache_limits.py (14 tests)

## Out of scope
- Embedding adapter (t-v1-llm-layer owns it).

## Edge cases
- Cache write races a policy bump: old namespace unreachable (EC-C-07).

## Verification
- [x] pytest green including degradation tests. Evidence: pytest tests/unit/test_cache_limits.py and tests/integration/test_cache_limits.py passed
- [x] A policy publish makes previously cached answers unreachable. Evidence: tests/integration/test_cache_limits.py::test_invalidate_tenant_makes_entries_unreachable and tests/integration/test_policy.py hook

## Definition of Done
- [x] All subticket checkboxes checked with evidence. Every box ticked with the files and tests above
- [x] No personalized answer is ever served from cache Evidence: test_personalized_content_never_stored and TestCacheableContent
