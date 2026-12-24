# t-v1-llm-layer: LLM adapters, prompts, usage (LLM-1)

Phase: Day 1 (pending)

## Source
- PRD: FR-13, FR-14, FR-18, FR-25, U-01, U-04, U-06, ED-07, ED-21, ED-22
- SPEC: Section 8

## Goal
The model agnostic LLM layer: HTTP adapters for completions and embeddings, the four versioned agents, usage and cost recording, and the failure seam hooks the evaluation needs.

## Subtickets

- [ ] Completion adapter interface + OpenRouter adapter (flash-lite model id from config) + Gemini direct fallback adapter, plain httpx, strict timeouts, no SDKs.
- [ ] Structured output path: JSON schema, one repair attempt on invalid output, typed exception on final failure (EC-F-04).
- [ ] Embeddings adapter for the semantic cache (config selected provider and model).
- [ ] Prompt store: src/llm/prompts/ with the four versioned prompts (lang-detector-v1, intent-extractor-v1, reply-composer-v1, guardrail-classifier-v1), version recorded per call (U-06).
- [ ] Usage recorder: llm_usage rows with prompt, completion, cached tokens, cost via the pricing table, latency, TTFT where the provider reports it.
- [ ] Provider prompt and prefix caching activated where supported (U-04), cached token usage recorded per call.
- [ ] Fallback chain: primary fails or times out, fallback provider, then typed failure to the caller (FR-17).
- [ ] Failure seam hooks: config selected stub transport for 429, 500, timeout, outage (ED-28, EV-29 to EV-33).
- [ ] Token accounting: running pipeline token count against TOKEN_BUDGET_PER_MESSAGE with degradation signal (FR-25).
- [ ] Unit tests with fake transports: schema validation, repair, fallback order, cost math, budget breach. Integration test against the real provider marked and skipped when no key.

## Out of scope
- Semantic cache mechanics (t-v1-cache-limits). Guardrail call sites (t-v1-guardrails).

## Edge cases
- Both providers down: typed AllProvidersDown, callers use templates (EC-F-02).
- Provider reports cached_tokens: recorded and priced at the cached rate (U-04).

## Verification
- [ ] pytest unit green including cost math and fallback order.
- [ ] One real-provider smoke test marked integration, runs when a key exists.

## Definition of Done
- [ ] All subticket checkboxes checked with evidence
- [ ] Feature code has zero provider SDK imports (checked by the e2e gate)
