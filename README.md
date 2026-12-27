# Retail Support Agent

An AI support agent for a retail group with three brands: **Aurora** (fashion), **ByteKart** (electronics) and **GreenLeaf** (grocery). Customers write in Bangla, English and Banglish. The agent answers from that brand's policy and that customer's orders only, takes safe actions (lookup, cancel, address change, refund request, handover), and moves money only through gated paths that can never double refund.

The application ships a complete server rendered operations UI with matrix green light and dark themes, mobile responsive layouts, a protected production interface sign-in, a live AI agent chat with damage photo and Bangla voice message controls, refund approvals, refund provenance, analytics with an admin customer lookup, and versioned policy management.

![AI Agent Chat in light mode](docs/assets/ui/ai-agent-chat-light.png)

![Protected interface access sign-in](docs/assets/ui/access-light.png)

## Frontend tour

| Surface | Path | What it does |
|---|---|---|
| Interface Access | `/access` | Shared production interface sign-in protected by `SITE_ACCESS_USERNAME` and `SITE_ACCESS_PASSWORD`; every HTML page redirects here until signed in |
| AI Agent Chat | `/` | Live chat interface backed by `POST /webhook`, with text, damage photo (JPG/PNG/WebP) and voice message (upload or browser recording) controls supporting text, photo, voice and combined inputs. Shows reply, detected language, policy version, decision id and recorded actions |
| Staff Login | `/login` | Signs in provisioned staff identities. Viewers land on Analytics, approvers and admins land on Approvals |
| Refund Approvals | `/approvals` | Queue for refunds above BDT 2,000 with pending age, amount, reason, required photo status and verdict, notes, approve/reject/requeue and provenance links. Approve is disabled until a required photo has a damaged verdict |
| Refund Provenance | `/approvals/{id}/provenance` | Human readable audit chain: request, decision, approvals, provider calls, idempotency key and timeline |
| Analytics | `/analytics` | Verdict-first summary, latency, cost, errors, cache and fallback rates, brand cards, pending approvals, ingestion report and admin customer lookup |
| Policies | `/policies` | Immutable version history per visible brand plus admin publish form with an effective date |

The UI uses a matrix green accent palette, a light sidebar with one-line descriptions for every destination, accessible labels, focus rings, reduced-motion handling and a light/dark theme toggle in the sidebar and mobile bar. The chat can send text only, an image only, a voice note only, image plus text, voice plus text, voice plus image or all three together. Media attachments are capped at 2 files (one image and one voice) and 4,000,000 combined bytes per message by default (`MEDIA_MAX_ATTACHMENTS`, `MEDIA_MAX_TOTAL_BYTES`), enforced in the browser and server before provider calls. The theme follows the operating system preference until the user chooses one, then remembers the choice. HTML pages send `Cache-Control: no-store` and CSS and JS URLs carry a content fingerprint so rebuilt assets never appear stale. The media controls use the same validated upload endpoints documented in the RUNBOOK; if vision or speech provider keys are empty, the chat marks them as needing a provider key and fails closed with a clear message instead of inventing a result.

<img src="docs/assets/ui/ai-agent-chat-dark.png" alt="AI Agent Chat in dark mode" width="100%">

<img src="docs/assets/ui/ai-agent-chat-mobile-dark.png" alt="AI Agent Chat mobile dark layout" width="320">

### Operations pages

<img src="docs/assets/ui/analytics-light.png" alt="Analytics dashboard with verdict summary and brand cards" width="100%">

<img src="docs/assets/ui/approvals-light.png" alt="Refund approvals page showing a pending refund with photo required verified" width="100%">

<img src="docs/assets/ui/approvals-mobile-light.png" alt="Refund approvals mobile layout" width="320">

<img src="docs/assets/ui/refund-provenance-light.png" alt="Refund provenance audit chain with photo check, decision, approval and provider timeline" width="100%">

<img src="docs/assets/ui/policies-dark.png" alt="Policy versions page in dark mode" width="100%">

## Original chat content you can try

The AI Agent Chat page posts the message to the real agent pipeline and shows the recorded outcome. Use these original sample messages from the seed data and launch examples:

| Scenario | Brand | Phone | Message | What the agent does |
|---|---|---|---|---|
| Damaged saree refund | aurora | `+8801711000001` | `Amar saree ta te ekta chhera ache, taka ferot chai. ORD-2001` | Replies in Banglish asking for the required damage photo and offers exchange with no action yet. Send the message again with a damage photo and the vision check must return damaged before the refund request above BDT 2,000 is created in `pending_approval` |
| Order status | aurora | `+8801716252221` | `status of ORD-1000 please?` | Replies with the shipped Cotton kurti facts for this customer only |
| Bangla policy question | greenleaf | `+8801711000001` | `আমার মধুর অর্ডারটা কবে আসবে?` | Replies in Bangla with the GreenLeaf delivery policy and the customer's own Honey order |
| Human handover | aurora | `+8801711000001` | `I want to talk to a human. This is the third time!` | Creates a handover record and sends an empathetic confirmation in the customer's language |
| Repeat refund request | aurora | `+8801711000001` | `Amar saree ta te ekta chhera ache, taka ferot chai. ORD-2001` again | Returns the existing request state, never opens a second money path |

The chat screenshot shows the damaged saree exchange flow in the live chat workspace with the agent response panel reporting language `banglish`, policy version `aurora-2026-11-15`, decision id and the `pending_approval` action card. The photo and voice controls sit above the composer and use the same backend media endpoints described below. The approvals and provenance screenshots show the above-limit ORD-2001 refund after the damage photo was verified, including the `photo required · verified` badge, the damaged vision verdict, the pending age, amount and the full audit chain with the immutable idempotency key.

## How the AI agent works

The chat is not a mock form. The browser posts the envelope to `POST /webhook`, which validates and runs the deterministic supervisor pipeline:

1. **Input guardrail**: screens injection, abuse, third party probing and out-of-scope requests.
2. **Language detection**: Bangla script, romanized Banglish markers or English, with conversation fallback.
3. **Intent extraction**: a versioned strict schema model call with one repair attempt, then fail closed.
4. **Policy and order grounding**: tenant scoped queries read only that brand's policy and that customer's own orders.
5. **Handlers**: order lookup, cancel with quoted confirmation, address change, refund request with threshold and confirmation or staff gates, and human handover.
6. **Output guardrail**: checks foreign references, invented amounts or windows, warranty durations and instruction-like text.
7. **Reply composition**: phrases resolved facts in the customer's language, or falls back to deterministic templates when providers are unavailable.
8. **Audit and telemetry**: decision, audit events, LLM usage and KPI rows are written in the same transaction.

Refunds above BDT 2,000 wait for staff approval in `/approvals`. Refunds at or below BDT 2,000 require the customer's reply with a quoted confirmation token. Every refund carries an immutable idempotency key created with the request row, and the background worker reconciles timeouts through the provider ledger with bounded retries. The local UI can be populated or reset with `python -m scripts.reset_demo_activity --yes` followed by `python -m src.cli.ingest`.

## How it stays safe

- Tenant isolation is enforced inside every query: one brand or customer physically cannot read another's data.
- Models handle language and intent only. Money, isolation and state transitions stay in deterministic code.
- Duplicate and out-of-order messages are idempotent with per conversation ordering.
- Every reply and refund can be explained from its append-only audit chain.
- Every external call has a timeout, bounded retries and a fallback, so outages degrade to honest templated replies.
- Staff surfaces are role and tenant scoped. Credentials are provisioned as argon2id hashes in `STAFF_USERS_JSON`, never committed.

## Quick start (fresh clone)

Requirements: Python 3.13, uv, Docker with compose.

```bash
git clone git@github.com:Mushfiqur-Rahman-Robin/retail-support-agent.git
cd retail-support-agent
cp .env.example .env          # set DEFAULT_LLM_PROVIDER=openrouter, OPENROUTER_API_KEY (or OPENROUTER_FALLBACK_API_KEY), OPENROUTER_MODEL, GEMINI_API_KEY, GEMINI_MODEL, POSTGRES_USER=rsa, POSTGRES_PASSWORD, POSTGRES_DB=retail_support, POSTGRES_HOST=localhost, POSTGRES_PORT=5434, REDIS_URL=redis://localhost:6381/0, STAFF_SESSION_SECRET, CORS_ALLOWED_ORIGINS=http://localhost:8000,http://127.0.0.1:8000 (optionally SITE_ACCESS_USERNAME and SITE_ACCESS_PASSWORD, both together, or leave both empty for an ungated local dev UI)
uv sync --extra dev
docker compose -f docker-compose.dev.yml up -d
```

The compose app service applies migrations, ingests the sample data and serves the app on port 8000. Open `http://localhost:8000`; if `SITE_ACCESS_USERNAME` and `SITE_ACCESS_PASSWORD` are set in `.env` (the production default, also recommended locally), you land on `/access` and sign in there first. Then `/` is the AI Agent Chat, `/login` is staff sign in, and `/approvals`, `/analytics` and `/policies` are the staff surfaces, plus `GET /health`, `GET /version`, `POST /webhook`, `POST /api/v1/media/images`, `POST /api/v1/media/audio` and the staff API. Host ports are remapped to avoid clashes: Postgres 5434, Redis 6381, payments 9000.

To sign in to the staff pages, generate an argon2id hash with the command in RUNBOOK Section 6 and add the identity to `STAFF_USERS_JSON` in `.env` (username, role, active, password hash and optional brand scope). The local untracked `.env` is provisioned with meaningful identities (`tanvir_admin`, `nadia_viewer`, `amina_approver`, `rafiq_approver`); passwords are never committed. Restart the stack after changing the staff list. The same `.env` file is the only environment file for local and production use. There is no `.env.production` (ED-56).

When running `pytest` while the dev app container is up, stop the app service first because its outbox worker shares the database with integration tests, then start it again:

```bash
docker compose -f docker-compose.dev.yml stop app
pytest
docker compose -f docker-compose.dev.yml start app
```

To run commands on the host instead of inside compose, point the environment at the remapped ports first: `POSTGRES_HOST=localhost`, `POSTGRES_PORT=5434`, `REDIS_URL=redis://localhost:6381/0`. Then `alembic upgrade head`, `python -m src.cli.ingest`, and `uvicorn src.api.main:app --reload --port 8000` work against the same stack.

## Tests, evaluation and load

```bash
pytest                                                   # unit + integration (compose stack up, stop app first)
python -m src.eval.run                                   # 39 case HTTP suite with failure seam, writes docs/reports/eval-report.md
python -m src.eval.redteam                               # generated attack suite, writes docs/reports/redteam-report.md and appends eval report
python -m load.run                                       # 50 concurrent Locust users plus approval race, writes docs/reports/load-test-report.md
python -m scripts.chaos_drill                            # kill mid provider call, restart, verify ledger, writes docs/reports/chaos-drill.log
./e2e_implementation_verification.sh                     # local end to end gate
```

The evaluation runner requires the service running with `FAILURE_SEAM_ENABLED=true` and `EVAL_STAFF_USERNAME` and `EVAL_STAFF_PASSWORD` configured for decision cost and audit reads. The load runner uses the load harness settings documented in `.env.example` and the load staff credentials in `STAFF_USERS_JSON`. The chaos drill needs the compose stack and `LOAD_STAFF_USERNAME` and `LOAD_STAFF_PASSWORD`. Reports are committed under `docs/reports/`. See RUNBOOK Section 2 for a plain language walkthrough of how the evaluation, load, chaos and red team programs work. Live evaluation and load runs spend provider credits, so avoid repeating them while a key has limited balance.

## Documentation

```bash
mkdocs serve    # local docs site
```

| Document | Contents |
|---|---|
| [PRD](docs/PRD.md) | Product requirements, approved baseline |
| [SPEC](docs/SPEC.md) | Behavioral contracts, data model, APIs, money, evaluation |
| [ARCHITECTURE](docs/ARCHITECTURE.md) | Components, boundaries, data flow |
| [SYSTEM_DESIGN](docs/SYSTEM_DESIGN.md) | ER and sequence diagrams |
| [PLANNING](docs/PLANNING.md) | Phases and gates |
| [ENGINEERING_DECISIONS](docs/ENGINEERING_DECISIONS.md) | Decision log with rationale |
| [RUNBOOK](docs/RUNBOOK.md) | Deploy, rollback, operate, evaluation, load, chaos |
| [AI_TOOLING](docs/AI_TOOLING.md) | AI tooling disclosure |
| [SCALING](docs/SCALING.md) | Growth to 200 brands and 1 million messages per day |
| [CODE_REVIEW](docs/CODE_REVIEW.md) | Review of the legacy refund module |
| [TEAM_PLAN](docs/TEAM_PLAN.md) | Two junior engineers, two week plan |
| [RELEASE_NOTES](docs/RELEASE_NOTES.md) | Version 1.0 release notes |
| [POSTMORTEM](docs/POSTMORTEM.md) | The double refund incident postmortem |
| [VIDEO_SCRIPT](docs/VIDEO_SCRIPT.md) | Demo walkthrough script |
| [TRACEABILITY_MATRIX](docs/TRACEABILITY_MATRIX.md) | Requirement to ticket to verification |

## Configuration

All configuration is environment based, documented in `.env.example` and [SPEC Section 18](docs/SPEC.md), with the recorded extensions `APP_REVISION` (ED-41), `OTEL_EXPORTER_OTLP_HEADERS` (ED-43), `OPENROUTER_FALLBACK_API_KEY` (ED-55), the single production `.env` convention (ED-56), the bonus media adapter keys (ED-52, ED-53), the media attachment caps `MEDIA_MAX_ATTACHMENTS` and `MEDIA_MAX_TOTAL_BYTES` (ED-62), alert thresholds (ED-51, ED-57) and the production interface gate keys `SITE_ACCESS_USERNAME` and `SITE_ACCESS_PASSWORD` (ED-61, both required in production, both empty to disable in local dev) and the strict browser CORS allowlist `CORS_ALLOWED_ORIGINS` (ED-68, exact origins only, localhost origins for local dev and the production subdomain on the server, required in production, wildcards rejected). Vision and speech use OpenRouter primary with Gemini direct fallback by default (`VISION_PROVIDER` and `ASR_PROVIDER` default to `openrouter_gemini`, ED-63). Voice Gemini fallback uses the dedicated `gemini-transcribe-1` model via `GEMINI_TRANSCRIBE_MODEL` with pinned pricing and media call cost accounting in `llm_usage`, `kpi_messages` and analytics (ED-64). A dedicated OpenAI-compatible vision or speech provider can still be selected with `openai_compatible` and `VISION_API_KEY` or `ASR_API_KEY` falling back to `OPENAI_API_KEY`. No secrets are ever committed. Placeholders are inert by design. Observability exports nothing when `OTEL_EXPORTER_OTLP_ENDPOINT` is empty, while structured JSON logs still go to stdout. The analytics error rate counts user visible errors, failed refunds and held refunds, while provider degradation remains visible in failure counts and fallback usage.

## Production deployment

The production stack uses one untracked `.env` file on the server, the immutable image published to GHCR by commit SHA, and the manual Deploy workflow with health verification and automatic rollback. Production startup requires the shared interface gate (`SITE_ACCESS_USERNAME`, `SITE_ACCESS_PASSWORD`) and at least one explicit `CORS_ALLOWED_ORIGINS` entry in addition to the staff, datastore and provider keys, so the HTML review surface is protected from random visitors and browser CORS stays exact. The production app binds `127.0.0.1:18010` behind nginx because another project on the shared VPS already uses `18000`. The complete owner action list is kept locally in the gitignored `.owner-actions.local.md`, covering VPS, SSH, DNS, TLS with certbot, repository secrets, production `.env`, optional Logfire and media keys, live deploy and rollback drill, walkthrough video, AI tooling review and RET-1 handover notes. A local gitignored `.test-questions.local.md` sheet lists manual test questions and expected answers.

## Repository layout

```
docs/          engineering documentation, tickets, reports and UI screenshots
src/           application packages (api, agents, domain, llm, guardrails, cache, infrastructure, workers, policies, staff, observability, config, eval, cli)
frontend/      Jinja2 templates and static assets (one CSS file, one small script, no Node toolchain)
tests/         unit and integration tests
data/seed/     invented sample data (orders, policies, events, payment mock, incident)
deploy/        nginx, deploy and rollback scripts
load/          Locust scenarios, fixture runner, invariant checks and report
scripts/       repository helper scripts including chaos drill and local demo activity reset
docs/reports/  committed cleaning, evaluation, load and chaos reports
```

## Voice and media scope

Bangla voice message intake is implemented in the API and the chat UI: upload audio or record a voice note in the composer, which posts to `POST /api/v1/media/audio` and sends the returned reference as `voice_ref` on `POST /webhook`. The configured speech adapter transcribes it and the transcript runs through the normal pipeline. Voice can be combined with typed text (stored as transcript plus typed note), a photo or both. Chat attachments also cover damage photos: the Attach photo control posts to `POST /api/v1/media/images` and sends `image_ref`, and the vision adapter checks the photo before a refund request or approval. Aurora damaged-item refunds require a damage photo and a damaged vision verdict: text-only claims get a localized request for the required photo, and missing, not damaged, uncertain or unavailable outcomes create no refund action. An image-only message runs the vision check and returns a localized prompt asking for the order number and refund or exchange choice rather than guessing an action (ED-62, ED-67). Vision and speech default to OpenRouter primary with Gemini direct fallback using the existing multimodal `OPENROUTER_MODEL`, `GEMINI_MODEL` for vision, `GEMINI_TRANSCRIBE_MODEL` default `gemini-transcribe-1` for voice, and the existing provider keys (ED-63, ED-64). Successful media calls record provider tokens and cost in `llm_usage` with call types vision and speech, and appear in message cost and analytics spend. Every event records its message type (`text`, `image`, `voice`, `mixed`) and included `message_kinds` in the database (ED-65). Dedicated OpenAI-compatible vision or speech providers remain optional through `VISION_PROVIDER` and `ASR_PROVIDER` set to `openai_compatible`. Real provider calls consume credits only for real uploads when failure seams are off. Real time phone voice calling needs a telephony gateway, streaming speech recognition and text to speech infrastructure that is intentionally outside this scope.

## License

Proprietary. All rights reserved by the project owner.
