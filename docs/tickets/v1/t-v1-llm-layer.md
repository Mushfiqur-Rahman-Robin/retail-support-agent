# t-v1-llm-layer: LLM adapters, prompts, usage (LLM-1)

Phase: Day 1 (complete)

## Source
- PRD: FR-13, FR-14, FR-18, FR-25, U-01, U-04, U-06, ED-07, ED-21, ED-22
- SPEC: Section 8

## Goal
The model agnostic LLM layer: HTTP adapters for completions and embeddings, the four versioned agents, usage and cost recording, and the failure seam hooks the evaluation needs.

## Subtickets

- [x] Completion adapter interface + OpenRouter adapter (flash-lite model id from config) + Gemini direct fallback adapter, plain httpx, strict timeouts, no SDKs. (src/domain/ports.py, src/llm/openrouter_adapter.py, src/llm/gemini_adapter.py, provider responses parsed into typed models in src/llm/provider_schemas.py)
- [x] Structured output path: JSON schema, one repair attempt on invalid output, typed exception on final failure (EC-F-04). (src/llm/client.py::complete_structured, tests test_invalid_output_is_repaired_once and test_double_failure_raises_invalid_output)
- [x] Embeddings adapter for the semantic cache (config selected provider and model). (src/llm/embeddings_adapter.py against the Gemini batchEmbedContents endpoint with strict GeminiEmbeddingResponse parsing, bounded retries, configured timeout and embeddings usage telemetry, tests tests/integration/test_llm_layer.py::TestEmbeddingsAdapter)
- [x] Prompt store: src/llm/prompts/ with the four versioned prompts (lang-detector-v1, intent-extractor-v1, reply-composer-v1, guardrail-classifier-v1), version recorded per call (U-06). (src/llm/prompts.py loader, files carry the version in the name)
- [x] Usage recorder: llm_usage rows with prompt, completion, cached tokens, cost via the pricing table, latency, TTFT where the provider reports it. (src/infrastructure/usage_repository.py, Decimal cost from src/config/pricing.py, cost math test asserts 0.000102 for a 1000 token call, buffered usage rows flush with decision_id and all call outcomes in the OBS-1 transaction flush)
- [x] Provider prompt and prefix caching activated where supported (U-04), cached token usage recorded per call. (OpenRouter usage.prompt_tokens_details.cached_tokens and Gemini usageMetadata.cachedContentTokenCount parsed and priced at the cached rate)
- [x] Fallback chain: primary fails or times out, fallback provider, then typed failure to the caller (FR-18). (src/llm/client.py::_complete_with_chain, malformed JSON and schema bodies become typed ProviderError before fallback, tests test_primary_failure_falls_back_to_gemini, test_malformed_primary_response_falls_back_to_gemini and test_both_providers_down_raises_typed_error)
- [x] Failure seam hooks: config selected stub transport for 429, 500, timeout, outage (ED-28, EV-29 to EV-33). (the adapters accept an injected httpx client, the seam is the transport: tests drive scripted responses through httpx.MockTransport, the eval ticket selects the seam via configuration)
- [x] Token accounting: running pipeline token count against TOKEN_BUDGET_PER_MESSAGE with degradation signal (FR-25). (src/llm/client.py BudgetState, test_budget_breach_degrades_typed)
- [x] Unit tests with fake transports: schema validation, repair, fallback order, cost math, budget breach. Integration test against the real provider marked and skipped when no key. (tests/integration/test_llm_layer.py, 29 collected tests including embeddings parsing, retry, timeout, provider selection, per task budget isolation, malformed provider 200 fallback, failed call retry counts and failure outcome telemetry, plus the honestly skipped real provider smoke)
- [x] OpenRouter fallback credential rotation: OPENROUTER_FALLBACK_API_KEY parsed as SecretStr, accepted alone or alongside the primary key, rotated only on 401/402/403 with the same provider/model and bounded attempt budget, inert placeholder in .env.example, config and MockTransport tests (ED-55). Evidence: src/config/settings.py openrouter_api_key_values, src/llm/openrouter_adapter.py, tests/unit/test_config.py::TestProviderRequirements::test_openrouter_fallback_key_alone_satisfies_the_provider_requirement and ::test_openrouter_keys_are_deduplicated_in_rotation_order, tests/integration/test_llm_layer.py::TestOpenRouterCredentialFallback, .github/workflows/cicd.yml eval secret accepts either key

## Live verification (2026-12-25)
- The OpenRouter primary path called google/gemini-2.5-flash-lite with the real key: strict JSON {language: banglish, confidence: 1.0}, 175 tokens in and 15 out, 2293ms.
- The Gemini direct fallback initially returned HTTP 404: gemini-2.5-flash-lite is closed to new Gemini direct users. The fallback pin moved to gemini-3.1-flash-lite (ED-07 amendment), reverified pricing, and the live call returned the strict JSON with 168 tokens in and 15 out.

## Out of scope
- Semantic cache mechanics (t-v1-cache-limits). Guardrail call sites (t-v1-guardrails).

## Edge cases
- Both providers down: typed AllProvidersDown, callers use templates (EC-F-02). (tested)
- Provider reports cached_tokens: recorded and priced at the cached rate (U-04). (parsed from both providers and priced)

## Verification
- [x] pytest unit green including cost math, fallback order and embeddings adapter. (217 collected, 216 passed, 1 honestly skipped smoke in the default suite)
- [x] One real-provider smoke test marked integration, runs when a key exists. (runs live outside the hermetic suite with the owner key, recorded above. Skipped in CI without the repository secret per ED-29)

## Definition of Done
- [x] All subticket checkboxes checked with evidence
- [x] Feature code has zero provider SDK imports (checked by the e2e gate)
