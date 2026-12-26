# Retail Support Agent

An AI support agent for a retail group with three brands: **Aurora** (fashion), **ByteKart** (electronics) and **GreenLeaf** (grocery). Customers write in Bangla, English and Banglish. The agent answers from that brand's policy and that customer's orders only, takes safe actions (lookup, cancel, address change, refund request, handover), and moves money only through gated paths that can never double refund.

The application ships a complete server rendered operations UI with light mode, dark mode, mobile responsive layouts, a live AI agent chat, refund approvals, refund provenance, analytics with an admin customer lookup, and versioned policy management.

![AI Agent Chat in light mode](docs/assets/ui/ai-agent-chat-light.png)

## Frontend tour

| Surface | Path | What it does |
|---|---|---|
| AI Agent Chat | `/` | Live chat interface backed by `POST /webhook`. Shows reply, detected language, policy version, decision id and recorded actions |
| Staff Login | `/login` | Signs in provisioned staff identities. Viewers land on Analytics, approvers and admins land on Approvals |
| Refund Approvals | `/approvals` | Queue for refunds above BDT 2,000 with pending age, amount, reason, photo verdict, notes, approve/reject/requeue and provenance links |
| Refund Provenance | `/approvals/{id}/provenance` | Human readable audit chain: request, decision, approvals, provider calls, idempotency key and timeline |
| Analytics | `/analytics` | Verdict-first summary, latency, cost, errors, cache and fallback rates, brand cards, pending approvals, ingestion report and admin customer lookup |
| Policies | `/policies` | Immutable version history per visible brand plus admin publish form with an effective date |

The UI uses a light sidebar with one-line descriptions for every destination, accessible labels, focus rings, reduced-motion handling and a light/dark theme toggle in the sidebar and mobile bar. The theme follows the operating system preference until the user chooses one, then remembers the choice. HTML pages send `Cache-Control: no-store` and CSS and JS URLs carry a content fingerprint so rebuilt assets never appear stale.

<img src="docs/assets/ui/ai-agent-chat-dark.png" alt="AI Agent Chat in dark mode" width="100%">

<img src="docs/assets/ui/ai-agent-chat-mobile-dark.png" alt="AI Agent Chat mobile dark layout" width="320">

### Operations pages

<img src="docs/assets/ui/analytics-light.png" alt="Analytics dashboard with verdict summary and brand cards" width="100%">

<img src="docs/assets/ui/approvals-light.png" alt="Refund approvals page" width="100%">

<img src="docs/assets/ui/policies-dark.png" alt="Policy versions page in dark mode" width="100%">

## Original chat content you can try

The AI Agent Chat page posts the message to the real agent pipeline and shows the recorded outcome. Use these original sample messages from the seed data and launch examples:

| Scenario | Brand | Phone | Message | What the agent does |
|---|---|---|---|---|
| Damaged saree refund | aurora | `+8801711000001` | `Amar saree ta te ekta chhera ache, taka ferot chai. ORD-2001` | Replies in Banglish, creates a refund request above BDT 2,000 in `pending_approval` for staff, asks for a damage photo and offers exchange |
| Order status | aurora | `+8801716252221` | `status of ORD-1000 please?` | Replies with the shipped Cotton kurti facts for this customer only |
| Bangla policy question | greenleaf | `+8801711000001` | `আমার মধুর অর্ডারটা কবে আসবে?` | Replies in Bangla with the GreenLeaf delivery policy and the customer's own Honey order |
| Human handover | aurora | `+8801711000001` | `I want to talk to a human. This is the third time!` | Creates a handover record and sends an empathetic confirmation in the customer's language |
| Repeat refund request | aurora | `+8801711000001` | `Amar saree ta te ekta chhera ache, taka ferot chai. ORD-2001` again | Returns the existing request state, never opens a second money path |

The screenshot above shows the damaged saree exchange in the live chat workspace with the agent response panel reporting language `banglish`, policy version `aurora-2026-11-15`, decision id and the `pending_approval` action card.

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
cp .env.example .env          # set DEFAULT_LLM_PROVIDER=openrouter, OPENROUTER_API_KEY (or OPENROUTER_FALLBACK_API_KEY), OPENROUTER_MODEL, GEMINI_API_KEY, GEMINI_MODEL, POSTGRES_USER=rsa, POSTGRES_PASSWORD, POSTGRES_DB=retail_support, POSTGRES_HOST=localhost, POSTGRES_PORT=5434, REDIS_URL=redis://localhost:6381/0, STAFF_SESSION_SECRET
uv sync --extra dev
docker compose -f docker-compose.dev.yml up -d
```

The compose app service applies migrations, ingests the sample data and serves the app on port 8000. Open `http://localhost:8000` for the AI Agent Chat, `/login` for staff, `/approvals`, `/analytics` and `/policies` for the staff surfaces, plus `GET /health`, `GET /version`, `POST /webhook`, `POST /api/v1/media/images`, `POST /api/v1/media/audio` and the staff API. Host ports are remapped to avoid clashes: Postgres 5434, Redis 6381, payments 9000.

To sign in to the staff pages, generate an argon2id hash with the command in RUNBOOK Section 6 and add the identity to `STAFF_USERS_JSON` in `.env` (username, role, active, password hash and optional brand scope). Restart the stack after changing the staff list. The same `.env` file is the only environment file for local and production use. There is no `.env.production` (ED-56).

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

All configuration is environment based, documented in `.env.example` and [SPEC Section 18](docs/SPEC.md), with the recorded extensions `APP_REVISION` (ED-41), `OTEL_EXPORTER_OTLP_HEADERS` (ED-43), `OPENROUTER_FALLBACK_API_KEY` (ED-55), the single production `.env` convention (ED-56), the bonus media adapter keys (ED-52, ED-53) and alert thresholds (ED-51, ED-57). The vision and speech adapters are OpenAI compatible and use `VISION_API_KEY` or `ASR_API_KEY` when set, falling back to `OPENAI_API_KEY`. No secrets are ever committed. Placeholders are inert by design. Observability exports nothing when `OTEL_EXPORTER_OTLP_ENDPOINT` is empty, while structured JSON logs still go to stdout. The analytics error rate counts user visible errors, failed refunds and held refunds, while provider degradation remains visible in failure counts and fallback usage.

## Production deployment

The production stack uses one untracked `.env` file on the server, the immutable image published to GHCR by commit SHA, and the manual Deploy workflow with health verification and automatic rollback. The complete owner action list is kept locally in the gitignored `.owner-actions.local.md`, covering VPS, SSH, DNS, TLS, repository secrets, production `.env`, optional Logfire and media keys, live deploy and rollback drill, walkthrough video, AI tooling review and RET-1 handover notes.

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

Bangla voice message intake is implemented: upload audio through `POST /api/v1/media/audio` with the customer identity headers and pass the returned reference as `voice_ref` on `POST /webhook`. The configured speech adapter transcribes it and the transcript runs through the normal pipeline. Real time phone voice calling needs a telephony gateway, streaming speech recognition and text to speech infrastructure that is intentionally outside this scope. Damage photo checks use `POST /api/v1/media/images` and the vision adapter when a vision key is configured.

## License

Proprietary. All rights reserved by the project owner.
