# Engineering Decisions - Retail Support Agent

| Field | Value |
|---|---|
| Version | v1.0 |
| Date | 2026-12-24 |
| Status | Active. Extends the approved PRD baseline (docs/PRD.md), never rewrites it. |
| Governance | Decisions are recorded before or with the change they authorize. A decision that contradicts the PRD needs the product owner's explicit instruction first. |

## 1. Purpose and scope

This file is the decision log for the Retail Support Agent. It records what was decided, why, what alternatives were rejected, and what best practice or evidence backs it. The first sixteen entries (ED-01 to ED-16) are the product owner's decisions recorded in the PRD (Section 19.1, OQ-1 to OQ-16). The rest are engineering decisions taken under the common ground delegation rule: trade-offs on common ground are delegated to the engineering side and grilled, hard constraints stay with the product owner.

Every decision here is binding for the SPEC, ARCHITECTURE, tickets, and code. If implementation reality contradicts a decision, the code is wrong or the decision gets a dated amendment. Silence is never an amendment.

## 2. Decision registry

### Product owner decisions (from the PRD, recorded verbatim in intent)

| Id | Decision | Summary |
|---|---|---|
| ED-01 | Agent architecture (OQ-1) | Deterministic supervisor plus specialized handlers plus four small LLM agents. Money, isolation and reproducibility stay in code. |
| ED-02 | Queue technology (OQ-2) | Postgres transactional outbox for effects, Redis for cache, dedup and rate limits. Outbox must never bloat the database or become a bottleneck (pruning, batched claims, tuned autovacuum, WAL monitoring). |
| ED-03 | MCP server (OQ-3) | Internal typed tool registry now, an MCP wrapper can come later over the same tools. |
| ED-04 | Frontend stack (OQ-4) | Server rendered pages: Jinja2 templates, one CSS file, one small script. No Node toolchain. |
| ED-05 | Deployment target (OQ-5) | Own VPS with a subdomain for the live URL. Vercel stays possible later with background workers re-hosted. |
| ED-06 | Seed data (OQ-6) | Byte identical copy of the invented sample data under `data/seed/`, provenance in the docs. The original brief stays in the gitignored `project_docs/`. |
| ED-07 | Model provider (OQ-7) | OpenRouter default adapter, flash-lite class model, Gemini direct fallback. Model id pinned in config with a price verification date. |
| ED-08 | Language fallback (OQ-8) | Mirror the message when confident, else the customer's last confident language in the conversation, else English. |
| ED-09 | Policy silence (OQ-9) | Route to handover, never invent a rule. |
| ED-10 | Window anchor (OQ-10) | Return windows anchor on the order date, limitation stated in replies where it changes the answer. |
| ED-11 | Threshold semantics (OQ-11) | Strict: refunds above BDT 2,000 need a human, BDT 2,000 auto approves. |
| ED-12 | Grafana (OQ-12) | Deferred. Logfire dashboards plus the in app analytics page cover the need. |
| ED-13 | Lighthouse (OQ-13) | Skipped for the server rendered UI. |
| ED-14 | Bonus timing (OQ-14) | All four bonuses planned, attempt order behind a green core: alerts, vision, voice, red team generator. Drop in reverse order if the timebox threatens the core. Amended 2026-12-24 by owner instruction: the bonus items are in scope for this delivery (previously framed as a stretch backlog), gates unchanged. |
| ED-15 | Provenance folder (OQ-15) | `project_docs/` stays gitignored, working copy under `data/seed/`. |
| ED-16 | Confirmation gate (OQ-16) | Cancellations and refunds up to the auto limit execute only after the customer confirms a quoted action. Above the limit the staff approval gates. Address changes stay execute and quote. |

### Engineering decisions

**ED-17 Repository layout: root Python project with `src/` packages.** The product owner chose the root `src/` layout on 2026-12-24. `pyproject.toml` and tooling stay at the root. Application packages live flat under `src/` (api, agents, domain, llm, guardrails, cache, infrastructure, workers, policies, staff, observability, config, eval, cli). `frontend/` holds Jinja2 templates and static assets served by the app. `tests/` holds unit and integration tests. `data/seed/` holds the sample data. `deploy/` holds infrastructure as code. The empty `backend/` directory from the initial scaffold is removed. Rationale: one service, no nested project root, leanest install and CI. Backed by: the established house src/ layout, the dependency-stability and config-management skills.

**ED-18 Web framework: FastAPI with uvicorn, Jinja2 for pages.** FastAPI is async native, validates with Pydantic at the boundary (type-safety skill), generates OpenAPI for the staff API, and supports TestClient based integration tests. Jinja2Templates serves the three staff pages and the demo page (ED-04). Alternative rejected: Flask (async story weaker), Django (heavier than needed). Backed by: framework-best-practices, api-design skills.

**ED-19 Persistence: PostgreSQL 16 via SQLAlchemy 2 async with asyncpg, migrations in Alembic.** Every customer-bearing table carries the tenant. Money is integer BDT. The outbox table is part of the same database and the same transaction boundary as domain writes (ED-02). Repository interfaces (ports) sit between handlers and queries so a database swap is an adapter change (portability contract). Backed by: database-management, database-query-optimization skills.

**ED-20 Redis roles: semantic cache, per conversation dedup marker, per phone rate limiting.** redis-py async client. No Redis Streams in v1 (ED-02 keeps effects in Postgres). Redis unavailability degrades, never breaks: cache bypasses, dedup falls back to the database unique constraint, rate limiting falls back to a conservative in-process limit. Backed by: performance-and-scaling skill, PRD EC-F-07.

**ED-21 All external integrations are plain HTTP adapters over httpx.** LLM completions (OpenRouter primary, Gemini direct fallback), embeddings for the semantic cache, and the payment provider mock are called over HTTP with strict timeouts and no vendor SDKs in feature code (U-01). Model ids, base urls and pricing live in configuration with a verification date. Rationale: U-01 model agnosticism is a hard contract, SDKs would pin vendors into feature code. Backed by: llm-development skill.

**ED-22 No agent framework.** The orchestration is explicit code in `src/agents/` (supervisor plus handlers). LangChain, LangGraph, CrewAI and friends are rejected: the deterministic supervisor (ED-01) needs explicit, testable control flow, and the lean codebase rule (U-09) rejects dependencies that add surface without value. A framework can be introduced later behind the same ports if open ended multi-step reasoning ever becomes a requirement. Backed by: dependency-management, complexity-optimization skills.

**ED-23 Money is integer BDT everywhere.** No floats touch an amount, in code, storage, logs, or API payloads. Cost accounting in USD uses Decimal, computed from configured pricing and rounded at the record boundary. Backed by: type-safety skill, PRD Section 11 rule 6.

**ED-24 Configuration is central and typed.** One `src/config/settings.py` built on pydantic-settings reads the environment once. Feature modules never read environment variables directly (config-management skill). Every setting has a default or is marked required. `.env.example` documents every key with an inert placeholder.

**ED-25 Staff authentication: config provisioned identities, argon2id hashes, signed session tokens.** Staff identities arrive as a JSON list in configuration (`STAFF_USERS_JSON`) with username, role (viewer, approver, admin), active flag, and an argon2id password hash. Login verifies with argon2 and issues a short lived HMAC signed session token (default 4 hours) delivered as an HttpOnly SameSite=Lax cookie for pages and a bearer token for the API. Password hashes are generated by the owner with a one line argon2 command documented in the runbook. No credentials are ever committed. Rationale: FR-26 says identities are provisioned from configuration at deploy time, and argon2 is the current password hashing standard. Backed by: security-auditer skill.

**ED-26 Confirmation gate implementation.** A quoted action is stored on the conversation row (single pending action per conversation) with a TTL, default 10 minutes, configuration `CONFIRMATION_TTL_SECONDS`. Affirmative tokens are configuration (`CONFIRMATION_AFFIRMATIVES`, default `["yes", "y", "confirm"]`). The match is exact and deterministic, never an LLM judgment (OQ-16). The idempotency key is created at quote time so confirmation and execution stay one path. Lapse or explicit decline writes an audit record and clears the pending action.

**ED-27 Build and tooling: uv, hatchling, Python 3.13, lockfiles via uv pip compile.** `requirements.txt` (runtime) and `requirements.dev.txt` (dev extra) are generated locks. Ruff for lint and format, mypy plus pyright for types, bandit and pip-audit for security, vulture for dead code, pre-commit and commitizen for hygiene. Backed by: dependency-stability, naming-conventions skills, house style.

**ED-28 Test stack: pytest, pytest-asyncio, pytest-cov.** Unit tests are offline and use fakes for ports. Integration tests run against dockerized Postgres and Redis from `docker-compose.dev.yml` with migrations applied first. Coverage gates: at least 80 percent overall, at least 85 percent for the money and identity core (U-10). The chaos drill (kill mid refund) runs as a script against the compose stack. Backed by: test-runner skill.

**ED-29 CI is split and honest.** `cicd.yml` runs lint, format check, mypy, pyright, bandit, vulture, pip-audit, unit plus integration tests with the coverage gate, and the MkDocs strict build, then builds and publishes the image to GHCR by commit SHA (lowercase repository path). deploy.sh is idempotent for the same tag (U-08 covers deployments). The evaluation job lands in the release task (Day 3) together with the suite itself, and from then on blocks deployment (FR-22). `deploy.yml` is a manual workflow that takes an image tag, deploys over SSH, and runs a health check with automatic rollback to the previous tag on failure. The eval job needs the `OPENROUTER_API_KEY` repository secret. Without it the job skips visibly rather than faking a pass. Backed by: deployments-cicd, git-conventions skills, honesty rules.

**ED-30 Local gate customizations.** The e2e verification script is customized for this repository: paths, compose file names, ticket tree, and two recorded deviations: RETRO.md is written after delivery (ED-31 keeps the check tolerant) and the Lighthouse check is skipped (ED-13). Every deviation is visible in the script output, never silent.

**ED-31 Retrospective timing.** RETRO.md is created after delivery when there is something real to retrospect on, per the PRD delivery outline. During the build, lessons land in MUST_DO_CHECKS.md immediately instead.

**ED-32 Semantic cache design.** Keys are namespaced by tenant and policy version so a policy bump invalidates instantly. Similarity uses the embedding adapter (ED-21) with a cosine threshold, default 0.93, configuration `SEMANTIC_CACHE_THRESHOLD`. Entries live 24 hours, capped per tenant, default 1000. Personalized answers (anything carrying a customer phone, order id, or refund state) are never cached. A cache hit records `cache_hit` on the KPI row. Cache bypass flag exists for tests. Backed by: U-03, PRD FR-14, caching design in the PRD.

**ED-33 Abuse controls.** Per phone rate limiting in Redis, default 30 messages per hour with burst 5, configuration. Optional webhook shared token, off by default (callers post freely), documented (EC-M-16). Request body cap 64 KiB returns 413 (EC-M-15).

**ED-34 Outbox operations.** Claims are batched (`FOR UPDATE SKIP LOCKED`, claim lease 60 seconds). Completed jobs are pruned on a schedule, default every 10 minutes, retaining 24 hours of history. High churn tables carry storage parameters in the migration (aggressive autovacuum for outbox and events). WAL growth and dead tuple checks ship as a monitoring query in the runbook with alert thresholds. Backed by: ED-02 product owner condition.

**ED-35 Diagrams: Mermaid sources under `docs/assets/`, embedded as rendered PNG figures.** The .mmd files are the editable sources. `./scripts/render-diagrams.sh` renders them to 2x scale PNG figures with mermaid-cli on a white background, and the figures are what the documents embed, so every viewer (GitHub, MkDocs, offline) shows them identically without JavaScript. After editing a source, re-run the script and commit the source and figure together. Sources and figures stay in sync with the document text.

**ED-36 Observability stack per U-07.** structlog JSON logs to stdout, OpenTelemetry spans on the OTLP protocol, exporter target from configuration. Pydantic Logfire attaches through the standard OTLP protocol by pointing the exporter at the Logfire region endpoint: no Logfire SDK is required in the application, keeping dependencies lean and the viewer swappable. Everything exported is masked: phones masked, message text omitted or truncated, full fidelity stays in the database for audit. Backed by: logging-and-tracing skill, PRD U-07.

**ED-37 Dev stack host ports (owner decision, 2026-12-24).** The development stack maps Postgres to host port 5434 and Redis to host port 6381 (previously 5433 and 6380). The product owner chose the remap on 2026-12-24 because another project's dev database and Redis keep those original host ports on the same machine. Application port 8000 and the payments mock port 9000 are unchanged. Host side commands set POSTGRES_HOST=localhost, POSTGRES_PORT=5434, REDIS_URL=redis://localhost:6381/0, as MUST_DO_CHECKS Section 4 records.

**ED-38 Initial schema value sets (engineering decision, 2026-12-24).** SPEC Section 6 names several columns as enums without listing their members. The initial migration fixes them. decision_outcome records what a processed message produced: answered, clarified, refused, blocked, handover, quoted, late_replay, error (duplicate replays add no decision row, so they need no outcome). llm_outcome records one model call: succeeded, failed, timeout, invalid_output (fallback and degradation stay visible through the provider, model and KPI fallback columns). conversations carries the row level claim column pair claim_token and claim_expires_at (a lease: a worker claims by setting both, the claim is valid while the lease holds). audit_events append only enforcement is two layers: UPDATE and DELETE revoked from PUBLIC, plus an unconditional trigger raising on UPDATE or DELETE, because the revoke alone cannot bind an application role that owns the table (the compose and CI reality). All domain foreign keys are ON DELETE RESTRICT: rows never cascade away silently.

**ED-39 Configuration and nullability resolutions from the Day 1 audit (engineering decision, 2026-12-24).** Three deviations surfaced by the independent audit are resolved as follows. First, REDIS_URL stays empty-defaulted outside production: SPEC Section 18 marks it required, the requirement is enforced by the production validator, and an empty value in dev and tests selects the documented cache disabled degradation mode of EC-F-07, which the t-v1-config ticket names as its edge case. Second, three nullable columns are tightened to match the SPEC convention that only explicitly marked columns are nullable: decisions.language_confidence and conversations.last_event_at become NOT NULL (detection confidence is always recorded per FR-13, and last_event_at is set at conversation creation), and approvals.note becomes NOT NULL with an empty string default because FR-11's optional note is stored as empty when absent. ingestion_runs.finished_at stays nullable because an in-flight run legitimately has no finish time yet. Third, the approvals optimistic concurrency guard is a database level UNIQUE (action_request_id, request_version): the second same version insert fails, so the lost update is impossible at the storage layer as well as in the staff module.

**ED-40 Ingestion cleaning policy (engineering decision, 2026-12-24, amended 2026-12-25 after the independent seed audit).** SPEC Section 4.5 fixes the rule list but leaves several resolutions open. They are fixed here. Bucket assignment: every raw row lands in exactly one of fixed (accepted, whether or not it carried a fix), rejected, or undecided (quarantined), and the three counts always equal the raw row count (AC-05.1). When several rules fire on one row, rejection outranks quarantine, which outranks acceptance, and every fired rule is recorded in quality_flags. Phone formats and prefix validation (PRD Section 9.1): the four accepted shapes normalize to E.164 +880, and the normalized number must match +880 1 followed by an allocated operator digit (3 to 9) and eight more digits, so 880 11x and 880 12x are not valid mobile numbers. An invalid phone on an order row rejects the row (identity is the primary key of the customer relationship: without it the row cannot participate in any flow, so it fails closed and nothing is stored). Dates: ISO, slash (day first) and day month year shapes parse. Anything unparseable or calendar impossible rejects (impossible_date). Zero totals quarantine and store (SPEC). An unknown tenant code rejects the row: a row claiming a tenant the group does not operate is defective data, not a customer order, so nothing is stored (amendment). Unknown status values quarantine and store with the status unknown, never guessed (SPEC). An unknown payment value quarantines but does not store the row: the payment_method bounded set has no unknown member and guessing is forbidden (SPEC 4.5, EC-D-11), so there is no honest value to persist and the row stays undecided and unloaded. A customer asking about it receives the not found answer (fail closed) (amendment). A missing item quarantines and stores the row with an empty item: the order exists, the field is unknown, and the empty string records that honestly (amendment). Non integer implied unit price rejects (ED-40 choice within the SPEC's reject or quarantine option). An item group with disagreeing integral unit prices quarantines every row of the group: without a recorded price change history no member is trustworthy, so no tie break chooses a winner (amendment). Exact duplicate rows are deduplicated into the fixed bucket and are not stored. A within run same key different content row overwrites by upsert semantics (none exist in the seed). Re-ingest upsert is INSERT ON CONFLICT DO NOTHING, not DO UPDATE: the seed is an initialization input, so system mutations such as a customer address change must survive re-ingestion, and the second run changes nothing either way (AC-05.3). Seed policy versions carry created_by seed-migration (schema seed) and the ingestion pass re-asserts the file backed versions aurora v2 (2026-11-15), bytekart v1 (2026-10-10) and greenleaf v1 (2026-09-01) with ON CONFLICT DO NOTHING, while the aurora v1 base (2026-03-01) is owned by the schema seed migration because the source file carries only the full current text. The startup ingestion runs behind SEED_INGEST_ON_START through the compose app service, which enables it for anything other than the literal false; the api lifespan hook must not run ingestion itself, so no double path exists.

## 3. Best practice guardrails (non negotiable)

1. Docstrings on every public module, class, function, and method (PEP 257), no comments on the obvious, no commented out code.
2. Naming: snake_case for modules and functions, PascalCase for classes, UPPER_SNAKE_CASE for constants, no abbreviations, no single letter names outside comprehensions, no double negatives.
3. Strict typing at every boundary (HTTP, config, provider payloads, queue payloads): Pydantic models, parse do not validate, extra fields forbidden, enums for bounded sets.
4. No magic numbers or urls in feature code. Everything named lives in config or a named constant with a source comment.
5. No secrets in code, logs, traces, tickets, or docs. Placeholders are inert.
6. Errors are typed domain exceptions, raised at the boundary that owns them, never swallowed. `except Exception: pass` is a review blocker.
7. Timeouts on every network call, retries bounded and backoff, fail closed everywhere.
8. Conventional commits, one logical change per commit, feature branch into dev, explicit merges to main, main is sacred, ask before every push.
9. Tests and documentation land in the same change as the code they cover.
10. The tenant and ownership scope lives inside every query, never in a post filter.

## 4. Amendment rules

- Amending an ED requires a dated entry under the decision with the reason and the product owner's sign off for product level changes.
- New decisions take the next ED number, never renumber old ones.
- Superseded decisions stay in the file with a superseded note and a pointer.
