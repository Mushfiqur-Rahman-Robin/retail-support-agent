# Retail Support Agent

An AI support agent for a retail group with three brands: Aurora (fashion), ByteKart (electronics), GreenLeaf (grocery). Customers write in Bangla, English and Banglish. The agent answers from that brand's policy and that customer's orders only, takes safe actions (lookup, cancel, address change, refund request, handover), and moves money only through gated paths that can never double refund.

Status: Day 1 complete. The approved engineering documentation is under [docs/](docs/index.md). Day 1 delivered the typed config, full schema and migrations, seed ingestion and cleaning report, webhook intake with ordering and confirmation gate, LLM adapters with prompt store and usage cost accounting, order lookup and templates, and the observability layer (JSON logs, OTel spans, KPI rows, masking). Day 2 actions and money and Day 3 proof and release follow.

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
cp .env.example .env          # set DEFAULT_LLM_PROVIDER=openrouter, OPENROUTER_API_KEY, OPENROUTER_MODEL, GEMINI_API_KEY, GEMINI_MODEL, POSTGRES_USER=rsa, POSTGRES_PASSWORD, POSTGRES_DB=retail_support, POSTGRES_HOST=localhost, POSTGRES_PORT=5434, REDIS_URL=redis://localhost:6381/0, STAFF_SESSION_SECRET
uv sync --extra dev
docker compose -f docker-compose.dev.yml up -d
```

The compose app service applies migrations, ingests the sample data, and serves the Day 1 API on port 8000: GET /health, GET /version and POST /webhook. The demo chat page and staff pages land with their later tickets. Host ports are remapped to avoid clashes: Postgres 5434, Redis 6381, payments 9000 (ED-37).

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
./e2e_implementation_verification.sh                     # local end to end gate
```

The 39 case evaluation runner (`python -m src.eval.run`) and Locust load test (`load/locustfile.py`) are Day 3 tickets (t-v1-eval and t-v1-load) and are not present yet.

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
| [RUNBOOK](docs/RUNBOOK.md) | Deploy, rollback, operate |
| [AI_TOOLING](docs/AI_TOOLING.md) | AI tooling disclosure |

## Configuration

All configuration is environment based, documented in `.env.example` and [SPEC Section 18](docs/SPEC.md), with the two recorded extensions APP_REVISION (ED-41) and OTEL_EXPORTER_OTLP_HEADERS (ED-43). No secrets are ever committed. Placeholders are inert by design. Observability exports nothing when OTEL_EXPORTER_OTLP_ENDPOINT is empty, while structured JSON logs still go to stdout.

## Repository layout

```
docs/          engineering documentation + tickets
src/           application packages (Day 1 onward)
frontend/      Jinja2 templates and static assets
tests/         unit and integration tests
data/seed/     invented sample data (orders, policies, events, payment mock, incident)
deploy/        nginx, deploy and rollback scripts
load/          Locust scenarios
```

## License

Proprietary. All rights reserved by the project owner.
