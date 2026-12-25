# Retail Support Agent

An AI support agent for a retail group with three brands: Aurora (fashion), ByteKart (electronics), GreenLeaf (grocery). Customers write in Bangla, English and Banglish. The agent answers from that brand's policy and that customer's orders only, takes safe actions (lookup, cancel, address change, refund request, handover), and moves money only through gated paths that can never double refund.

Status: implementation complete (Days 1 to 3). The approved engineering documentation is under [docs/](docs/index.md). The service covers the typed configuration, full schema and migrations, seed ingestion, webhook intake with ordering and confirmation gate, LLM adapters with cost accounting and OpenRouter fallback credential rotation (ED-55), order lookup and templates, observability, cancel/address/handover actions, the refund state machine with an idempotency keyed outbox worker, staff authentication and approvals, policy versions, cache and rate limits, analytics and provenance, a refreshed server rendered operations UI with a human readable provenance page, the 39 case evaluation suite plus the generated red team suite, the 50 concurrent user Locust load test, the crash recovery chaos drill, CI with the evaluation gate and the manual deploy workflow. All four gated bonus items are implemented: analytics alerts, damage photo vision check, Bangla voice message intake and the red team generator. Voice support is audio message transcription. A real time phone call is intentionally not available because it needs telephony, streaming speech recognition and text to speech infrastructure that is outside this scope. Production uses the single `.env` file convention (ED-56). Remaining product owner actions are tracked in the traceability matrix, runbook and the local gitignored `.owner-actions.local.md`: live VPS deployment and rollback drill, repository OpenRouter secret, production `.env` values, U-19 history rewrite decision, optional Logfire and media provider keys, walkthrough video, AI tooling review and RET-1 handover retrospective.

## How it stays safe

- A deterministic supervisor runs every message through the same stations. Models handle language, never money or data boundaries.
- Tenant isolation is enforced inside every query: one brand or customer physically cannot read another's data.
- Refunds above BDT 2,000 need staff approval. Below the limit they need the customer's confirmation of a quoted action. Every refund carries an immutable idempotency key, so retries, crashes and redeliveries can never double refund.
- Duplicate and out-of-order messages are handled idempotently with per conversation ordering.
- Every reply and refund can be explained from its append-only audit chain.
- Every external call has a timeout, bounded retries and a fallback, so provider outages degrade to honest templated replies instead of failures.

## Quick start (fresh clone)

Requirements: Python 3.13, uv, Docker with compose.

```bash
git clone git@github.com:Mushfiqur-Rahman-Robin/retail-support-agent.git
cd retail-support-agent
cp .env.example .env          # set DEFAULT_LLM_PROVIDER=openrouter, OPENROUTER_API_KEY (or OPENROUTER_FALLBACK_API_KEY), OPENROUTER_MODEL, GEMINI_API_KEY, GEMINI_MODEL, POSTGRES_USER=rsa, POSTGRES_PASSWORD, POSTGRES_DB=retail_support, POSTGRES_HOST=localhost, POSTGRES_PORT=5434, REDIS_URL=redis://localhost:6381/0, STAFF_SESSION_SECRET
uv sync --extra dev
docker compose -f docker-compose.dev.yml up -d
```

The compose app service applies migrations, ingests the sample data, and serves the API and pages on port 8000: the AI agent chat demo at `/`, staff login at `/login`, refund approvals at `/approvals`, refund provenance at `/approvals/{id}/provenance`, analytics at `/analytics`, policy versions at `/policies`, plus `GET /health`, `GET /version`, `POST /webhook`, `POST /api/v1/media/images`, `POST /api/v1/media/audio` and the staff API. Host ports are remapped to avoid clashes: Postgres 5434, Redis 6381, payments 9000 (ED-37). The UI pages carry no-store HTML headers and fingerprinted CSS and JS URLs so rebuilt assets never appear stale.

To sign in to the staff pages, generate an argon2id hash for a password with the command in RUNBOOK Section 6 and add the identity to `STAFF_USERS_JSON` in `.env` (username, role, active, password hash and optional brand scope). Restart the stack after changing the staff list. The JSON configuration is the single source of truth per ED-25 and startup sync mirrors it into the staff table without storing plaintext passwords.

If local analytics looks noisy from prior test or confirmations traffic, stop the dev app container and run `python -m scripts.reset_demo_activity --yes` followed by `python -m src.cli.ingest` to clear runtime activity while preserving seed orders and policies (see RUNBOOK Section 6a). The helper refuses to run in production.

When running `pytest` while the dev app container is up, stop the app service first (`docker compose -f docker-compose.dev.yml stop app`) because its outbox worker shares the database with the integration tests, then start it again (`docker compose -f docker-compose.dev.yml start app`).

To run commands on the host instead of inside compose, point the environment at the remapped ports first: `POSTGRES_HOST=localhost`, `POSTGRES_PORT=5434`, `REDIS_URL=redis://localhost:6381/0`. Then `alembic upgrade head`, `python -m src.cli.ingest`, and `uvicorn src.api.main:app --reload --port 8000` on a free port.

Send one sample message:

```bash
curl -s -X POST http://localhost:8000/webhook \
  -H 'Content-Type: application/json' \
  -d '{"event_id":"e01","tenant":"aurora","from":"+8801711000001","seq":1,"sent_at":"2026-12-21T10:00:00+06:00","text":"Amar saree ta te ekta chhera ache, taka ferot chai. ORD-2001"}'
```

## Tests, evaluation, load

```bash
pytest                                                   # unit + integration (compose stack up)
python -m src.eval.run                                   # 39 case HTTP suite with failure seam, writes docs/reports/eval-report.md
python -m src.eval.redteam                               # generated attack suite, writes docs/reports/redteam-report.md and appends eval report
python -m load.run                                       # 50 concurrent Locust users plus approval race, writes docs/reports/load-test-report.md
python -m scripts.chaos_drill                            # kill mid provider call, restart, verify ledger, writes docs/reports/chaos-drill.log
./e2e_implementation_verification.sh                     # local end to end gate
```

The evaluation runner requires the service running with `FAILURE_SEAM_ENABLED=true` and `EVAL_STAFF_USERNAME` and `EVAL_STAFF_PASSWORD` configured for decision cost and audit reads. The load runner uses the load harness settings documented in `.env.example` and the load staff credentials in `STAFF_USERS_JSON`. The chaos drill needs the compose stack and `LOAD_STAFF_USERNAME` and `LOAD_STAFF_PASSWORD`. Reports are committed under `docs/reports/`. See RUNBOOK Section 2 for a plain language walkthrough of how the evaluation, load, chaos and red team programs work and what the failure seam does. Live evaluation and load runs spend provider credits, so avoid repeating them while a key has limited balance.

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

## Configuration

All configuration is environment based, documented in `.env.example` and [SPEC Section 18](docs/SPEC.md), with the recorded extensions APP_REVISION (ED-41), OTEL_EXPORTER_OTLP_HEADERS (ED-43), OPENROUTER_FALLBACK_API_KEY (ED-55), the single production `.env` convention (ED-56), the bonus media adapter keys (ED-52, ED-53) and alert thresholds (ED-51, ED-57). The vision and speech adapters are OpenAI compatible and use VISION_API_KEY or ASR_API_KEY when set, falling back to OPENAI_API_KEY. No secrets are ever committed. Placeholders are inert by design. Observability exports nothing when OTEL_EXPORTER_OTLP_ENDPOINT is empty, while structured JSON logs still go to stdout. The analytics error rate counts user visible errors, failed refunds and held refunds, while provider degradation remains visible in the failure counts and fallback usage rate.

## Repository layout

```
docs/          engineering documentation + tickets
src/           application packages (Day 1 onward)
frontend/      Jinja2 templates and static assets
tests/         unit and integration tests
data/seed/     invented sample data (orders, policies, events, payment mock, incident)
deploy/        nginx, deploy and rollback scripts
load/          Locust scenarios, fixture runner, invariant checks and report
scripts/       repository helper scripts including the chaos drill
docs/reports/  committed cleaning, evaluation, load and chaos reports
```

## License

Proprietary. All rights reserved by the project owner.
