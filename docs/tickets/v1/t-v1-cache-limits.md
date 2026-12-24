# t-v1-cache-limits: Semantic cache, dedup marker, rate limits (CCH-1)

Phase: Day 2 (pending)

## Source
- PRD: U-03, U-04, ED-32, ED-33, EC-C-07, EC-F-07
- SPEC: Section 13

## Goal
Redis roles with degradation that never breaks flows: semantic cache for generic policy answers, a fast dedup marker under the database authority, and per phone rate limits.

## Subtickets

- [ ] Semantic cache: tenant and policy version namespaced keys, embedding lookup via the adapter, cosine threshold 0.93, TTL 24h, cap 1000 per tenant.
- [ ] Never cache personalized content: phone, order id, refund state, conversation state (EC-Y-19).
- [ ] Cache hit recorded on the KPI row; bypass flag for tests.
- [ ] Policy bump invalidates the tenant namespace (ED-32, EC-C-07).
- [ ] Dedup marker: short TTL pre-check, database unique constraint remains the authority (EC-M-02).
- [ ] Rate limiter: token bucket 30 per hour burst 5, 429 with the rate_limited code and a polite templated note (EC-S-03, EC-S-06).
- [ ] Degradation: Redis unavailable means cache bypass, db dedup authority, conservative in-process limiter (EC-F-07).
- [ ] Tests: cache hit and miss, threshold boundary, invalidation, personalized bypass, rate limit trip, degradation paths.

## Out of scope
- Embedding adapter (t-v1-llm-layer owns it).

## Edge cases
- Cache write races a policy bump: old namespace unreachable (EC-C-07).

## Verification
- [ ] pytest green including degradation tests.
- [ ] A policy publish makes previously cached answers unreachable.

## Definition of Done
- [ ] All subticket checkboxes checked with evidence
- [ ] No personalized answer is ever served from cache
