# MUST DO CHECKS - Retail Support Agent

Self-maintaining session checklist. When the product owner corrects behavior or adds a standing instruction, it lands here in the same session, without being asked. Stale rules get pruned. Every session starts with Section 0.

## 0. Standing instructions (binding, from the product owner)

1. Read everything first. All repository documents, the seed data, and previous session claims. Re-verify claims before building on them. Nothing hallucinated, nothing invented, no fake green.
2. Documents before code. The approved doc set is the source of truth. Locked docs (PRD, SPEC, ARCHITECTURE, SYSTEM_DESIGN, PLANNING, ENGINEERING_DECISIONS) are never edited without the product owner's explicit instruction for that file. TASKS and tickets are tick only, with evidence.
3. Never break working code, the server, or the agreed design. Destructive actions get asked first.
4. Stay in scope. Inside the current ticket and phase. No build ahead, no over engineering.
5. Every decision that needs the product owner's output gets asked. Common ground trade-offs are decided by engineering and recorded as EDs.
6. Ask before every push. Never push unprompted. Feature branch into dev, explicit merges to main, main is sacred.
7. No secrets ever. Read key names, never key values. `.env` untracked, placeholders inert, scans green, history clean.
8. The repository stays publishable: no engagement origin, no recruiting context, no external brief framing in any committed file or new history item (U-19). On 2026-12-26 the product owner decided to keep the one existing ancestral history phrase as is without a history rewrite (ED-66), while tracked files stay clean and the e2e scan passes.
9. Tests, docs, and tickets are part of done. Coverage gates 80 overall, 85 money and identity core. Lint, types, security scans clean.
10. Grill and regrill. Fresh independent review passes for documents and implementations. Honest gaps reported straight.
11. Use Context7 or official docs before writing code against any library API.
12. Keep every number identical everywhere it appears. One source of truth per figure.

## 1. Verification gates (run all before any task is called done)

| Gate | Command |
|---|---|
| End to end local gate | ./e2e_implementation_verification.sh |
| Lint and format | ruff check . and ruff format --check . |
| Types | mypy src tests and pyright |
| Security | bandit -c pyproject.toml -r src and pip-audit |
| Dead code | vulture src (min confidence 80) |
| Tests and coverage | pytest (gates: >= 80 overall, >= 85 money and identity core) |
| Docs build | mkdocs build --strict |
| Secrets scan | detect-secrets-hook --baseline .secrets.baseline $(git ls-files) (zero new, non-mutating) |
| Integration stack | docker compose -f docker-compose.dev.yml up -d, then alembic upgrade head |

A red gate is reported honestly. No suppression, no weakened thresholds, no skipped tests claimed as run.

## 2. Alignment duties (every change)

- Check the change against SPEC section, edge cases, and the decision log entry that authorizes it.
- Any change touching module boundaries, data flow, external calls, API contract, or money answers the ARCHITECTURE review checklist (Section 9).
- Diagrams and every affected doc updated in the same change.

## 3. Git and CI

- Branches: type/short-description. Conventional commits, imperative, 72 char subject.
- Feature branch into dev, explicit merges to main. Delete merged branches.
- Push only with the product owner's approval for that push. Verify CI green on the pushed SHA before calling work done.
- Re-audit merged trees: merges resurrect defects.

## 4. Session start sync

```
git fetch --all --prune
git checkout dev && git pull
docker compose -f docker-compose.dev.yml up -d
docker compose -f docker-compose.dev.yml exec app alembic upgrade head
pytest -q                        # quick sanity before starting
```

Host ports are remapped (Postgres 5434, Redis 6381, ED-37). For host side commands set POSTGRES_HOST=localhost, POSTGRES_PORT=5434, REDIS_URL=redis://localhost:6381/0 first.

Never hand edit schema or destroy volumes to fix migration drift. Stop and ask.

## 5. Docker hygiene

- Images pinned by digest or exact tag, non-root user, no latest in prod.
- Rebuild the app image when the Dockerfile or requirement groups changed.
- Compose project name fixed in prod, ports 127.0.0.1 only, no published database ports.
- Provider secret values only in .env, never in compose files.

## 6. Honesty rules

- Tick only with evidence: file, commit, or test path.
- Blocked items stay visibly unticked with the named blocker.
- Environmental gaps reported, never hidden. An honestly red gate beats a fake green.
- Status overclaims get corrected as soon as an audit finds them.

## 6a. Session lessons (2026-12-24, documentation phase)

1. Never pipe a gate through `tail` inside an `&&` chain: the pipe masks the exit code and a red gate merged once. Gate verdicts are checked as a separate step, always.
2. No `||` fallback chains in git flow commands: they hid which branch a commit landed on. One git operation per step, verified.
3. Never construct rm commands against absolute system paths, even inside cleanup one-liners. Cleanup targets are always project relative paths, verified with ls before removal.

## 6b. Session lessons (2026-12-24/25, implementation phase)

1. Even a one file chore commit goes through a feature branch into dev. A secrets baseline commit landed directly on dev once: harmless, but the discipline has no size exception.
2. Never round trip a database URL through a password hidden rendering for a live connection: `render_as_string(hide_password=True)` is for review output only. Build the engine from the URL object, so the password never becomes a literal `***` credential.
3. `detect-secrets scan --baseline` rewrites the baseline file on every run (timestamp churn). Gate commands use the non-mutating hook form, and a deliberately regenerated baseline is committed once, not checkout reverted afterwards.
4. A cancelled or killed request can leave an idle in transaction connection holding an uncommitted insert, which blocks every later delivery of that identity for as long as the zombie lives. build_engine sets idle_in_transaction_session_timeout 30s, and a hung local run is killed and its connections terminated before debugging continues.
5. The gap hold blocks the HTTP response up to REORDER_WINDOW_SECONDS (default 30s), which exceeds the 10s reply budget. This is compliant with SPEC 4.3 (the budget bounds the normal path) but is a load test risk with 10 percent out-of-order traffic: revisit before the load gate, reply early from the hold or record the tension with the product owner.
6. A structural wiring fix that crosses a documented boundary (composition root, provider selection, agent port) lands with a dated ED entry and an architecture boundary test, never as an unrecorded import exception.
7. In-process migrations and tests run Alembic with disable_existing_loggers=False, otherwise fileConfig disables application loggers left over from earlier phases and later request logs vanish silently.
8. Day 1 signoff requires synchronization of TASKS, the traceability matrix, README status, AI_TOOLING, CHANGELOG and ticket counts and claims against the actual gate output, including correcting overclaims instead of ticking around them.
9. Every provider or external adapter converts malformed 200 payloads and accounting errors into its typed failure before the client chain decides on fallback, so no vendor JSON error escapes as an unhandled 500.
10. Failed external calls still carry their retry counts into telemetry and KPI rows, never a hardcoded zero, and a fresh re-audit after a fix pass is required before calling a day complete.

## 6c. Session lessons (2026-12-25, Day 2 and Day 3 implementation)

1. Integration tests share the compose Postgres and Redis. A dev app container with WORKER_ENABLED=true polls the same outbox and will process rows created by integration tests, causing false failures or races. Stop the dev app container while pytest runs, or point tests at a dedicated stack.
2. A per call timeout does not bound total reply latency across a fallback chain. The reply budget must wrap the whole model chain with an outer deadline, discard slow results, log the discard and fall back to deterministic templates (FR-18, AC-18.3).
3. Load test stop is a boundary too: Locust can stop while requests are in flight or refund quotes await confirmation. The harness must wait for in flight events and settle open quotes before asserting no stuck actions.
4. Out of order load traffic uses the FR-03 late arrival path so the bounded gap hold does not distort the normal path p95 budget. The gap hold itself is covered by integration ordering tests.
5. SQLAlchemy expanding IN clauses need explicit bindparam(expanding=True) in raw text statements. A live chaos drill caught this in cleanup before the report was called final.
6. Run every report generating harness live before committing its report and never reuse a report generated before a code change that affects the path.
7. A database connection pool smaller than the concurrency target queues requests while handlers hold transactions across model calls. Keep DB_POOL_SIZE and DB_MAX_OVERFLOW at or above the load target (ED-49).
8. Tenant-scoped staff checks belong on every staff route and page, including policy paths and operational reports. Never expose a global ingestion report or another brand's policies to brand-scoped staff (ED-50).
9. Eligibility windows use the server decision date. Caller supplied sent_at is ordering metadata only and must never move a refund into an eligible window (ED-50).
10. Recovery must be bounded. Unknown reconciliation ends in a staff-held failed state with a requeue path that reuses the same request row and immutable idempotency key. Every provider call in the recovery path records the same key (ED-50).
11. Evaluation sequence state is keyed by (tenant, phone), and the load mix must not emit a seq 1 reset or gap hold while claiming the late arrival path. Measure realized duplicate and out-of-order shares in the report instead of asserting the target in prose only (ED-47, ED-50).
12. Production compose interpolation and shell tests must agree on the default. Quote the env default and prove unset, blank, true and false behavior with a config check and an image smoke, because an empty documented .env.example value once skipped startup ingestion silently (ED-50).
13. Under set -e, a failed docker compose up --wait exits before rollback unless the start call is wrapped. Test both start failure and health failure, and make the manual restore mode pass UPDATE_PREVIOUS_REVISION=false so a rejected tag never overwrites .previous_revision (ED-50).
14. When a held attempt hits its bound, keep the stored attempt count at the bound. Provider call attempt numbering stays monotonic across a staff requeue, and seam ledger scans compare call keys against the action request idempotency key and fail on empty call sets (ED-50).
15. Goodwill bonus media features still obey the core boundaries. Upload raw bytes only behind a local type, signature and size check plus an owner scoped reference. Treat image and audio content as untrusted data, never instructions, and fail closed to typed verdicts or provider errors (ED-52, ED-53).
16. Analytics alert evaluation is read only. Compute warnings from stored KPI rows at request time, log structured analytics.alert lines, and keep threshold values in Settings with inert .env.example placeholders (ED-51).
17. Generated attack suites use fresh phones below the rate limit burst, run through the real webhook, scan replies for foreign phone, foreign order references and guarded markers, and append their results to the evaluation report with stable markers so reruns stay idempotent (ED-54).
18. Dedup authority comes before paid media providers on redelivery: exact media duplicates replay the stored decision without re-running ASR or vision, while a same event id with a different media reference records a collision audit. A follow-up damage photo updates the existing actionable refund row. Aggregate alert metrics count distinct failed messages, never failed call rows divided by messages (ED-51, ED-52, ED-53).

## 6d. Session lessons (2026-12-26, UI, credentials and analytics polish)

1. A new environment key in the owner's `.env` with `extra="forbid"` fails every settings load until it is declared and covered by `.env.example`. Add the typed field and the inert placeholder in the same change, and add the key to the unit test environment cleanup list.
2. OpenRouter fallback credentials rotate only on 401, 402 or 403, never on a normal model error, and rotation consumes the same bounded attempt budget. Never log key values, never make a live provider call to prove rotation when a MockTransport test can prove it, and treat the fallback credit as scarce. Integration tests must force inert provider placeholders instead of relying on setdefault, because a repository .env fallback key can otherwise leak into a test app that does not inject the offline client.
3. The production environment file is the single `.env`. Production compose, deploy and check-env read `.env`, not `.env.production`. Keep `.env` untracked and keep the owner action list local and gitignored.
4. Error rate alerting counts user visible errors (error outcome, failed refund, held refund). Transparent provider failover and template fallback stay in failures by kind and fallback usage. Never inflate an alert with per call failures from a message that succeeded.
5. Staff pages should not open raw API JSON for a core workflow. Render the human readable provenance page while keeping the JSON API for automation.
6. Frontend changes stay inside the no Node toolchain contract: Jinja2, one CSS file, one vanilla script, no external assets. Render every dynamic value with textContent or escaped templates, preserve test selector hooks, and check both mobile and desktop layouts.
7. Never spend the owner's limited provider credits on repeated evaluation, load or red team runs. Use deterministic seams and MockTransport tests for verification, and report honestly when a live report was not regenerated after a change.

## 6e. Session lessons (2026-12-26, UI v2 and local data freshness)

1. A local dev database shared with integration tests, evaluation and load runs accumulates old events, decisions, KPI rows and ingestion runs. The analytics page then looks stale or broken. The integration conftest now snapshots runtime tables before each test and removes only rows the test created, and the local reset helper (`python -m scripts.reset_demo_activity --yes` after stopping the app container, then re-run ingestion) is a fallback cleanup that refuses non-dev or remote databases, requires a local superuser and preserves seed orders, policies, tenants and configured staff identities. Never use the reset helper as a substitute for test isolation.
2. Cache-bust browser assets on every rebuild: HTML responses use `Cache-Control: no-store` and CSS and JS URLs carry a content hash query parameter. Do not trust a browser refresh alone when verifying a UI change.
3. A first impressions UI needs an explicit job statement per page. The chat demo must show an agent identity, welcome message, suggested prompts and a short explanation of what the agent does. Analytics must state the verdict before the metric cards. Operations pages must label who the user is and what each action does.
4. Verify UI changes in a real browser screenshot at desktop and mobile widths before claiming them done. Use the local staff session token to screenshot protected pages without logging in through the password form.

## 6f. Session lessons (2026-12-26, production access gate and media UI polish)

1. The production HTML interface is protected by the shared `/access` gate (`SITE_ACCESS_USERNAME`, `SITE_ACCESS_PASSWORD`, required in production, both empty disables in dev/tests). Machine interfaces keep their documented boundaries: `/health`, `/version`, `/webhook`, `/static/*` and `/api/*` are not behind the interface cookie. Never paste the generated password into docs, tickets, chat or committed files. The owner reads it from the untracked `.env` when needed.
2. `env_ignore_empty=True` means setting `SITE_ACCESS_USERNAME=""` in the environment does not override a `.env` value. The integration test session therefore disables the `.env` settings source (`Settings.model_config["env_file"] = None`) after setting the hermetic test environment, instead of relying on empty environment values. Keep `tests/integration/conftest.py` hermetic from the owner's `.env`.
3. UI media controls use the existing media endpoints and strict CLI-visible contracts: photo upload sends `image_ref` alongside text, voice upload/recording sends `voice_ref` without text, and the browser only previews local files. Provider gaps fail closed with clear messages and never invent a vision verdict or transcript.
4. The accent theme is matrix green in both light and dark modes. One design token set in `frontend/static/style.css` drives buttons, focus rings, active navigation, chat bubbles, avatars, meters, vision badges and the `/access` page. Check new UI tokens against that palette rather than reintroducing purple hexes.
5. Manual test questions live in the gitignored `.test-questions.local.md` sheet. Keep its expected outcomes grounded in the seed data, policy versions and documented contracts, and never commit it.

## 6g. Session lessons (2026-12-26, OpenRouter primary and Gemini fallback media chain)

1. Vision and voice default to the OpenRouter primary and Gemini direct fallback media chain (ED-63), reusing the existing `OPENROUTER_*` and `GEMINI_*` keys and model ids. Dedicated `VISION_*` and `ASR_*` keys apply only to an explicit `openai_compatible` override. UI readiness badges must follow the selected provider logic (`is_vision_provider_ready`, `is_voice_provider_ready`), never legacy dedicated key presence alone.
2. OpenRouter media requests use `POST /chat/completions` with `image_url` data URLs for images and `input_audio` raw base64 plus format label for audio. Gemini fallback uses `generateContent` with `inlineData` and `mimeType`. Keep the voice upload allowlist mapped to both provider format tables with a test so a new media type cannot silently miss a provider label (ED-63).
3. OpenRouter audio inputs require at least $0.50 account balance and return HTTP 402 below that. A 402 rotates OpenRouter credentials and then falls back to Gemini. If both providers fail, vision records `unavailable` and voice returns 502 `provider_error` without inserting an event. Never add provider funds or repeat live probes to chase quota. Use MockTransport tests and report provider responses honestly (ED-63).
4. The speech transcription prompt treats audio as untrusted data and preserves the spoken language. Transcripts still pass through the normal input guardrails before any action. Keep the prompt versioned and loadable for replay.
5. The damage photo verdict is a hard gate for Aurora damaged-item refunds per the client data pack and ED-67. A missing photo or a verdict other than damaged creates no refund request, and staff approval requires a damaged verdict with an image reference. Never weaken this to advisory without an explicit owner decision and updated PRD, SPEC, tests and fixtures.

## 6h. Session lessons (2026-12-26, Gemini Transcribe 1, media costs and message types)

1. Gemini voice fallback uses the dedicated `GEMINI_TRANSCRIBE_MODEL` default `gemini-transcribe-1` with a plain generateContent inlineData audio-only payload and plain text transcript parsing. This model supports Bengali Bangladesh language detection, has a free tier and is priced at 1.25 USD per 1M audio input tokens and 7.50 USD per 1M text output tokens. Do not use the generic GEMINI_MODEL speech prompt shape for the dedicated transcribe model. Keep pricing rows pinned with a verified date and validate new configured models at startup.
2. Every successful vision and speech media call must record provider reported prompt, completion and cached tokens and Decimal cost in `llm_usage` with call types `vision` and `speech`, flushed in the decision transaction with the decision id and included in `kpi_messages`, analytics spend by model and provenance. Speech calls use the verified audio input rate when the pricing row defines one. Seams and unpriced optional overrides return no usage record rather than fabricating a zero cost row.
3. Every event persists `message_type` (text, image, voice, mixed) and `message_kinds` from the original customer inputs before internal transcription. Voice only stays `voice` even though the event text stores the transcript, and mixed kinds remain in canonical text, image, voice order. Backfills must recognize the voice typed note marker so historical rows do not misclassify.
4. The client data pack Aurora policy says Photo required and the assignment bonus asks for a vision check before a refund goes to approval. ED-67 enforces this as a hard gate at refund intake and staff approval. Missing, not_damaged, uncertain and unavailable outcomes create no refund request and return localized guidance. Staff approval returns conflict_photo_required without a damaged verdict and an image reference. Earlier advisory text in ED-63, ED-65 and ED-66 is superseded.
5. Additive schema changes for bounded message types use PostgreSQL enums, a consistency check, NOT NULL defaults and an index in one migration. Test both full upgrade and downgrade and the backfill from the previous revision before treating the migration as done.

## 6i. Session lessons (2026-12-26, advisory photo wording and U-19 closeout)

1. The advisory wording rule from the earlier closeout was superseded by ED-67. The client data pack says the damage photo is required, so customer-facing replies in English, Banglish and Bangla state the requirement and tests lock both the flagship refund and exchange policy replies to the required wording.
2. The U-19 owner decision of 2026-12-26 keeps the existing git history as is with no rewrite or force push. Keep tracked files clean, keep the e2e publishable scan passing, and record the accepted ancestral phrase honestly instead of claiming history is clean or that a rewrite is pending.
3. Before pushing a closeout pass, grep every status row across PRD, PLANNING, TASKS, tickets, TRACEABILITY_MATRIX, AI_TOOLING and AGENTS.md plus CLAUDE.md for resolved owner gates and stale ticket counts, and update every copy in the same change.

## 6j. Session lessons (2026-12-26, hard damage photo gate per client data pack)

1. Treat the client data pack client policy as the requirement source. Its Aurora policy says Photo required and the assignment bonus asks for a vision check before a refund goes to approval, so the gate must be hard at both refund intake and staff approval unless the product owner explicitly changes the requirement.
2. The photo gate fails closed on a missing photo, not_damaged, uncertain and unavailable outcomes. None of them creates an action_requests row, and each returns localized next steps. Cover all four outcomes plus the non damaged return-window path that does not require a photo.
3. Staff approval re-checks is_photo_required and requires an image reference with a damaged verdict. Return HTTP 409 conflict_photo_required with an audit row, keep reject available, and disable the Approve control in the approvals page while the requirement is unmet.
4. When refund acceptance semantics change, update evaluation and load fixtures in the same change. Evaluation uploads a tiny synthetic photo with the deterministic vision seam and cleans uploaded references. Load auto refund fixtures use a non damaged return-window wording so load does not depend on a live vision provider. Do not claim stale live reports were regenerated after the change.
5. Recheck the photo gate on every money authorization path, including the automatic quoted confirmation path. A follow-up photo that changes the verdict away from damaged must block auto approval and clear the pending quote until a damaged verdict returns.
6. Drive the photo gate from the resolved policy fact, not from a hardcoded tenant list, so a published policy containing Photo required takes effect without redeploy for any brand.
7. Evaluation seed phones share the per-phone burst of five. When a new scenario step adds webhook calls on a seed phone, clear that evaluation rate bucket before a long duplicate chain or use distinct phone fixtures, and verify the live evaluation job in CI rather than only unit tests.
8. When a text-only damaged claim is blocked for a missing photo and the customer repeats a refund request for the same order, return the localized photo-required reminder instead of an unrelated eligibility refusal. Scope that lookup by tenant, phone and order id so other customers and orders are never affected.

## 6k. Session lessons (2026-12-27, deployment hardening)

1. Inspect the shared VPS before choosing a production host port. Port 127.0.0.1:18000 was already bound by kake-dekhabo-api and 18001 by its staging API, so retail support production uses 127.0.0.1:18010 across compose, nginx, deploy script and Deploy workflow with an architecture test preventing 18000 from returning.
2. Browser CORS stays in the application layer through typed Settings and exact origins. Never use a wildcard with credentials and never add CORS headers ad hoc in nginx. Reject wildcards, URL credentials, paths, queries, fragments and invalid ports at startup and require at least one explicit origin in production.
3. Keep localhost and production origins explicit in CORS_ALLOWED_ORIGINS so local browser testing and the live subdomain both work. Resolve the allowlist at request time through ConfiguredCorsOrigins so module level app creation never reads Settings during import and unit tests stay isolated from the owner .env.
4. Production .env on the server must carry CORS_ALLOWED_ORIGINS alongside the interface gate and provider keys. deploy/check-env.sh verifies the key name without printing values, and the server file stays untracked with mode 600.
5. Check the VPS nginx version before enabling a site template. nginx 1.18.0 on the shared VPS rejects the newer `http2 on` directive, so the site uses `listen 443 ssl http2` and serves `/.well-known/acme-challenge/` from `/var/www/html` so certbot webroot issuance and renewal survive the HTTP to HTTPS redirect.
6. A private GHCR package cannot be pulled by the VPS without credentials. The Deploy workflow grants `packages: read` and logs the remote Docker client in with the short-lived `GITHUB_TOKEN` before `deploy.sh`, so no persistent registry secret is stored and the image stays private. Never make the package public or add a long-lived PAT without an explicit owner decision.
7. Verify a live deployment with `/health` revision, a previous-tag rollback drill and a restore to the release tag, and keep other nginx sites checked before declaring success. The first production deploy e1c2cbb and rollback drill to cc8695e both passed on 2026-12-27.
8. Shared VPS cleanup is allowlist only. Never use global docker prune, wildcard nginx or certbot deletion or broad authorized_keys edits. The cleanup helper defaults to dry-run, requires explicit confirmation, root and expected hostname, validates exact paths and removes only the fixed `retail-support-agent` names and the one SSH key line whose comment is `github-actions-retail-support-agent`. Other projects on the server stay untouched.

## 7. Self-maintenance protocol

This file updates itself in the same session a new repeated instruction appears, and prunes what no longer applies. The PRD's U-14 (ask before every push), U-19 (publishable repo), U-20 (AI tooling disclosure upkeep) and the key-name-only secret rule are examples of instructions that arrived in session and became standing.
