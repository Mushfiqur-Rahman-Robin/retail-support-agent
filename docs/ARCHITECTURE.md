# ARCHITECTURE - Retail Support Agent (v1)

| Field | Value |
|---|---|
| Version | v1.0 |
| Date | 2026-12-24 |
| Status | Authoritative for system structure. Derived from the approved PRD and the decision log. |

## 1. System overview

A modular monolith: one FastAPI service, one PostgreSQL database, one Redis, the payment provider mock, and background workers inside the same service process pool. Seven server rendered pages are served by the same application: the production interface sign-in at `/access` (ED-61), the chat workspace at `/` with text, damage photo and Bangla voice controls supporting every supported input combination (ED-62), staff login at `/login`, refund approvals at `/approvals`, refund provenance at `/approvals/{action_request_id}/provenance`, analytics at `/analytics`, and policy versions at `/policies`. No separate frontend build, no agent framework, no message broker. Every external capability sits behind an adapter (LLM providers, media providers, embeddings, payment provider) so swaps are configuration. Damage photo and voice transcription use the OpenRouter primary and Gemini direct fallback media chain by default (ED-63). Gemini voice fallback uses the dedicated Gemini Transcribe 1 model and successful media calls record token usage and cost in `llm_usage` (ED-64). Every event stores its message type (text, image, voice or mixed) and included kinds (ED-65). Aurora damaged-item refunds require a damage photo and a damaged vision verdict before request acceptance and staff approval (ED-67), with missing or unconfirmed photo outcomes creating no refund request.

```
                 ┌────────────────────────────────────────────────┐
 channel ──────► │ POST /webhook                                  │
                 │   supervisor pipeline (src/agents/supervisor)  │
                 │     validate → dedup → order → guardrail in    │
                 │     → identity → intent (LLM) → handler        │
                 │     → output guardrail → compose (LLM)         │
                 │     → audit                                    │
                 └───────────────┬────────────────────────────────┘
                                 │ reply (never waits on money)
        ┌────────────────────────┼───────────────────────────────┐
        ▼                        ▼                               ▼
  PostgreSQL 16            Redis                             LLM adapters
  domain + outbox          semantic cache, dedup marker,     OpenRouter (primary)
  workers claim jobs       rate limits                       Gemini (fallback)
        │                                                    embeddings adapter
        ▼
  mock_payments.py (unmodifiable) ◄── refund_execute workers
  pages: /access /login /approvals /approvals/{id}/provenance /analytics /policies   demo: /
```

## 2. Component map

| Component | Path | Responsibility | Must not do |
|---|---|---|---|
| api | src/api | HTTP surface: webhook, staff API, production interface access gate, pages, health. Pydantic boundary schemas | Business rules |
| agents (supervisor) | src/agents | The deterministic pipeline: stations in fixed order, routing, verification of extractor claims, confirmation gate | Interpret language, decide money outcomes |
| handlers | src/agents/handlers | Lookup, cancel, address change, refund request, handover. Policy rules and authorization per capability | Talk HTTP, read env |
| domain | src/domain | Entities, typed exceptions, templates (bn/banglish/en), money state machine transitions | I/O |
| llm | src/llm | Adapter implementations (OpenRouter, Gemini, OpenRouter-Gemini vision and speech media chain with Gemini Transcribe 1 voice fallback, optional OpenAI compatible media adapters), embeddings adapter, prompt store, usage recording | Implement anything but the ports in src/domain/ports.py, or be imported except at composition time |
| guardrails | src/guardrails | Input and output rule screens, classifier calls, fail closed verdicts | Business decisions beyond screening |
| cache | src/cache | Redis semantic cache, dedup marker, rate limiter | Hold personal data in cache keys or values |
| infrastructure | src/infrastructure | Postgres repositories (tenant scoped queries), payment provider adapter, Redis client | Leak scope from callers |
| workers | src/workers | Outbox claim loop, refund execution, recovery sweep, prune | Skip idempotency keys |
| policies | src/policies | Policy version resolver, effective date logic, structured fact extraction | Invent facts |
| staff | src/staff | Identity verification (argon2), session tokens, role checks | Store or log credentials |
| eval | src/eval | Runs the 39 case suite over HTTP against the service and writes reports | Import domain internals (it exercises the service like an external caller) |
| cli | src/cli | Entry points: ingest, and future operations commands | Business logic (thin dispatch only) |
| observability | src/observability | structlog config, OTel spans, KPI writers, cost accounting, masking | Log secrets or unmasked phones |
| config | src/config | Typed settings, one place, env only here | Hold secrets in code |

## 3. Key design decisions

Summaries only, full rationale in docs/ENGINEERING_DECISIONS.md.

| Decision | Choice | Why it holds |
|---|---|---|
| ED-01 architecture | Deterministic supervisor, specialized handlers, 4 small LLM agents | Correct under failure, reproducible evals, cost cap |
| ED-02 effects | Postgres outbox, Redis for hot state | Crash safe money, same transaction as domain, owner condition on bloat |
| ED-21 integrations | Plain HTTP adapters over httpx | No vendor SDKs in feature code (U-01) |
| ED-22 framework | No agent framework | Explicit control flow, lean deps |
| ED-16/ED-26 confirmation | Quote, deterministic affirmative, TTL | Ungated writes need a non-language gate |
| ED-25 staff auth | Config identities, argon2id, signed sessions | FR-26 contract, no credentials committed |
| ED-07 models | OpenRouter flash-lite primary, Gemini fallback | Cost cap, prompt caching, language quality |
| ED-36 observability | structlog + OTel core, Logfire via config | Portable, masked exports |

## 4. Module boundaries and import rules

- api imports agents, staff, config, observability. Never llm providers or infrastructure internals.
- agents imports domain, policies, guardrails, cache (interfaces), infrastructure (repositories), and the LLM port defined in src/domain/ports.py. It never imports from src/llm directly (the adapter wires the port at composition time). Never api.
- handlers import domain, policies, infrastructure repositories. Never api, never llm directly.
- llm imports config, observability. Provider details never leave src/llm.
- infrastructure imports config, domain. Repositories accept scope parameters (tenant, phone) as arguments, enforced in SQL.
- workers import domain, infrastructure, observability. Never api.
- The port layer: handlers and workers depend on abstract repository and gateway interfaces defined in src/domain/ports.py. Tests inject fakes.
- No cycles. A violation is a review blocker (best-practice-advocate).

## 5. Data flow

1. Webhook receive: validate envelope (Pydantic), classify the original customer inputs into message type and kinds, insert event row (unique constraint arbitrates races, ED-65).
2. Duplicate: replay stored outcome. Collision: 400 + audit.
3. Order: conversation row claim (SELECT FOR UPDATE), seq logic per FR-03.
4. Guardrail in: screens, then classifier if uncertain. Block means templated refusal, decision recorded, done.
5. Identity: normalize phone, load conversation.
6. Contentless pre-screen: no alphabetic content, templated prompt, zero model calls. Image-only messages still run the vision check and return the localized image-received template asking for the order details (ED-62).
7. Language: heuristic tiers, classifier only for mixed, fallback chain.
8. Intent: extractor with strict schema. Fail closed after one repair attempt.
9. Route: handler per intent. Handlers verify claims against the database, apply policy facts, and either answer (reads), quote (confirmation gate), execute-and-quote (address change), create request (refund, handover), or refuse. An Aurora damaged-item refund checks the required photo gate first and creates no request when the photo is missing or the vision verdict is not damaged (ED-67).
10. Money writes: the action_requests row is created in the same transaction as the decision. No outbox row exists yet: the refund gate (customer confirmation on the auto path, staff approval above the limit) must pass first. The reply returns immediately.
11. Output guardrail: draft checked against resolved facts. Blocked drafts replaced by templates.
12. Compose: composer phrases in the resolved language from resolved facts. Timeout falls back to the deterministic template.
13. Audit: decision row, audit_events rows, llm_usage rows including vision and speech media calls with Decimal cost, kpi_messages row, same transaction as the state change.
14. Workers: claim outbox batch (SKIP LOCKED), execute refund via provider adapter with idempotency key, classify outcome, advance state machine, reconcile unknowns via ledger, write provider_calls and audit rows.
15. Approvals: staff approves (version guard). An is_photo_required request must have an image reference and a damaged vision verdict or the approval returns conflict_photo_required. State moves to provider_pending and the outbox row is enqueued in the same transaction.
16. Recovery: refund_recover sweep on startup and schedule resumes pending and unknown requests.
17. Prune: outbox_prune deletes completed rows older than retention.

## 6. External dependencies

| Dependency | Interface | Failure behavior |
|---|---|---|
| OpenRouter (LLM) | HTTP adapter, strict timeouts | Fallback to Gemini, then templates |
| Gemini direct (LLM fallback) | HTTP adapter | Templates (EC-F-02) |
| OpenRouter media chain primary (ED-63) | HTTP chat completions adapter with image_url or input_audio, bounded retries, credential rotation on 401/402/403, strict timeouts | Fallback to Gemini direct media chain |
| Gemini direct media chain fallback (ED-63, ED-64) | HTTP generateContent adapter with inlineData, bounded retries, strict timeouts, GEMINI_MODEL for vision and GEMINI_TRANSCRIBE_MODEL default gemini-transcribe-1 for voice | Fail closed: vision records unavailable which blocks required-photo refund requests and approval, voice returns 502 provider_error |
| Embedding provider | HTTP adapter | Cache disabled, flows continue |
| mock_payments.py | HTTP adapter, idempotency keys | Classification per Section 12.2, recovery sweep |
| PostgreSQL | asyncpg via repositories | Health degraded, intake returns retryable 5xx (EC-F-06) |
| Redis | redis-py | Cache bypass, db dedup authority, conservative limiter (EC-F-07) |

## 7. Deployment view

Single VPS: nginx (TLS, only public entrypoint) → app container (uvicorn) on 127.0.0.1:18010, postgres and redis containers with no published ports, mock-payments container internal. Images immutable by SHA from GHCR. deploy.sh pulls by tag, runs migrations, health checks, auto rollback on failure. Production requires the shared interface gate credentials (ED-61), so the HTML review surface is not open to random visitors while `/webhook`, `/health` and `/version` stay reachable for integrations and deploy verification. Browser CORS uses an exact allowlist from `CORS_ALLOWED_ORIGINS` covering localhost and the production subdomain, never a wildcard (ED-68). compose files: docker-compose.dev.yml (dev with published debug ports) and docker-compose.prod.yml (isolated, named project, log rotation, mem limits). Scale out path documented in the SCALING deliverable (Day 3).

## 8. Non-goals

No agent framework, no microservices, no message broker, no Node build, no multi region, no real channel connectors, no customer accounts, no partial refunds, no push notifications. Full list: PRD Section 5.2.

## 9. Architecture review checklist

Any change that touches a module boundary, data flow, external dependency, API contract, or the money path must answer:

1. Which requirement (FR/EC/ED) demands this change?
2. Does any station move out of deterministic code into a model?
3. Does any query lose its tenant or ownership scope?
4. Does any money state transition lose its idempotency key, its audit row, or its outbox ordering?
5. Does any new external call gain timeout, retry bound, and fallback?
6. Does the change keep templates in all three registers for every user facing fallback?
7. Are the diagrams and the docs updated in the same change?
8. Does the ticket record the evidence?
