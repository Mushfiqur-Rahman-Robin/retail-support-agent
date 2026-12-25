# RUNBOOK - Retail Support Agent

Operational steps: local run, deployment, rollback, seed reload, policy publish, staff provisioning, health and monitoring, Logfire attach, incident basics.

## 1. Local development

```
git clone git@github.com:Mushfiqur-Rahman-Robin/retail-support-agent.git
cd retail-support-agent
cp .env.example .env          # fill DEFAULT_LLM_PROVIDER, OPENROUTER_API_KEY, OPENROUTER_MODEL, GEMINI_API_KEY, GEMINI_MODEL, POSTGRES_USER, POSTGRES_PASSWORD, POSTGRES_DB, POSTGRES_HOST, POSTGRES_PORT, REDIS_URL, STAFF_SESSION_SECRET
uv sync --extra dev            # or: uv pip install -r requirements.txt -r requirements.dev.txt
docker compose -f docker-compose.dev.yml up -d
```

The compose `app` service applies migrations, ingests the sample data behind `SEED_INGEST_ON_START` and serves the API and pages on port 8000. Check: GET http://localhost:8000/health returns ok with the revision. Open http://localhost:8000 for the demo chat page.

For host side commands, point the environment at the remapped ports first: `POSTGRES_HOST=localhost`, `POSTGRES_PORT=5434`, `REDIS_URL=redis://localhost:6381/0`. Then `alembic upgrade head`, `python -m src.cli.ingest`, and `uvicorn src.api.main:app --port 8000` work against the same stack.

Webhook smoke test (one seed line):

```
curl -s -X POST http://localhost:8000/webhook \
  -H 'Content-Type: application/json' \
  -d '{"event_id":"e01","tenant":"aurora","from":"+8801711000001","seq":1,"sent_at":"2026-12-21T10:00:00+06:00","text":"Amar saree ta te ekta chhera ache, taka ferot chai. ORD-2001"}'
```

## 2. Tests and programs

```
pytest                         # unit + integration (compose stack up first, stop the dev app worker while tests share its database)
pytest --cov=src --cov-fail-under=80
./e2e_implementation_verification.sh                    # local gate
python -m src.eval.run         # 39 case evaluation with failure seam, writes docs/reports/eval-report.md
python -m load.run             # 50 concurrent Locust users and approval race, writes docs/reports/load-test-report.md
python -m scripts.chaos_drill  # kill the app container mid slow provider call, restart, verify recovery, writes docs/reports/chaos-drill.log
```

Evaluation prerequisites: the app running with `FAILURE_SEAM_ENABLED=true`, `WORKER_ENABLED=true`, `EVAL_BASE_URL`, `EVAL_STAFF_USERNAME`, `EVAL_STAFF_PASSWORD`, `PAYMENTS_BASE_URL`, and host side datastore settings. The runner provisions and removes its own fixture orders.

Load prerequisites: `LOAD_BASE_URL`, `LOAD_USERS` (default 50), `LOAD_SPAWN_RATE` (default 5), `LOAD_DURATION_SECONDS` (default 300), `LOAD_MAX_ERROR_RATE` (default 0.01), `LOAD_STAFF_USERNAME`, `LOAD_STAFF_PASSWORD`, `LOAD_SECOND_APPROVER_USERNAME` and `LOAD_SECOND_APPROVER_PASSWORD`, with those two approver usernames present in `STAFF_USERS_JSON`. The runner provisions and removes its own synthetic orders and prints the exact reproduction command in the report.

Chaos prerequisites: the compose dev stack, `PAYMENTS_BASE_URL`, `LOAD_BASE_URL`, and the load approver credentials. The script kills and restarts the `app` service container and writes the timeline and invariants to the drill log.

## 3. Deployment (VPS, ED-05)

Prerequisites: the product owner provisions the VPS, the DNS subdomain and the GitHub secrets (`OPENROUTER_API_KEY` for the CI evaluation gate, plus `VPS_HOST`, `VPS_USER`, `VPS_SSH_KEY` and optional `VPS_KNOWN_HOSTS` for `.github/workflows/deploy.yml`). Optional repository variables are `DEPLOY_PATH` (default `/opt/retail-support-agent`) and `LIVE_URL` for the public health check. CI publishes images to GHCR by commit SHA. Without `OPENROUTER_API_KEY` the evaluation gate skips visibly with a job notice and a job summary line, rather than faking a pass.

Manual deployment from GitHub Actions: open the `Deploy` workflow, run it with `image_tag` set to the 40 character commit SHA, and watch the deploy, health verification and automatic rollback step. Directly on the server:

```
# on the server, first time
./deploy/check-env.sh                  # verifies required env keys exist (never prints values)
IMAGE_TAG=<sha> ./deploy/deploy.sh     # pull, migrate, health check, switch
```

deploy.sh behavior: pull the image by tag, run migrations, start the new app container on the internal network, health check `/health` (must report the same SHA), then switch nginx upstream. Health failure after switch triggers a non-recursive automatic rollback to the previous tag without overwriting `.previous_revision`. `.github/workflows/deploy.yml` passes `DEPLOY_PATH` through both remote calls, verifies the previous tag is healthy after a failure and explicitly restores it only when the automatic rollback did not succeed.

## 4. Rollback

```
./deploy/rollback.sh                          # redeploys the recorded previous tag
TAG=<sha> ./deploy/rollback.sh                # or an explicit tag
```

deploy.sh records the previous revision in .previous_revision on every successful deploy, so rollback.sh always has a target. Migrations follow expand then contract, so an application rollback never needs a schema rollback. Record every rollback in the incident log.

## 5. Policy publish (no redeploy)

```
curl -X POST https://<subdomain>/api/v1/policies/aurora/versions \
  -H "Authorization: Bearer <staff-token>" \
  -H 'Content-Type: application/json' \
  -d '{"content": "...", "effective_from": "2027-01-01"}'
```

Effective dates in the future keep the old version answering until the date. Publishing invalidates the tenant cache namespace. Every decision stores the version it used.

## 6. Staff provisioning (ED-25)

Generate an argon2id hash (one line, never committed):

```
python -c "from argon2 import PasswordHasher; print(PasswordHasher().hash('your-password'))"
```

Put the identity into STAFF_USERS_JSON in the server environment (username, role, active, password_hash). Restart the app. First admin provisions the rest through the API or by editing the env list.

## 7. Health and monitoring

- GET /health reports app, database, Redis and revision (ED-41). Provider reachability is not probed on the health route because that would spend tokens on every probe. Provider failures surface through typed fallback behavior and the kpi_messages fallback_used flag.
- Outbox and WAL checks (ED-34 product owner condition), run on a schedule:

```
-- queue depth and age (alert if depth > 100 or oldest > 5 minutes)
SELECT count(*), max(created_at) FROM outbox WHERE status IN ('pending', 'claimed');
-- dead tuples on churn tables (alert if > 10000)
SELECT relname, n_dead_tup FROM pg_stat_user_tables WHERE relname IN ('outbox','events','kpi_messages');
-- WAL size trend (alert on sustained growth)
SELECT pg_size_pretty(pg_wal_lsn_diff(pg_current_wal_lsn(), '0/0'));
```

- Prune job runs every 10 minutes, retaining 24 hours of completed outbox rows.

## 8. Logfire attach (ED-36, ED-43)

The service emits structured JSON logs to stdout and OpenTelemetry spans through the OTLP protocol to `OTEL_EXPORTER_OTLP_ENDPOINT`. To view the traces and logs in Logfire, create a Logfire project and a write token, then set `OTEL_EXPORTER_OTLP_ENDPOINT` to the Logfire project OTLP base endpoint (for example the project URL without `/v1/traces`) and `OTEL_EXPORTER_OTLP_HEADERS` to `Authorization=Bearer <logfire-write-token>`. The observability module exports traces to `<endpoint>/v1/traces` and logs to `<endpoint>/v1/logs`, with no Logfire SDK installed. Phones are masked and message text is truncated or omitted in every export. Empty `OTEL_EXPORTER_OTLP_ENDPOINT` keeps spans as local no-ops while JSON logs still flow to stdout. Removing Logfire is clearing those two env keys.

## 8a. Bonus media, alerts and red team operations (ED-51 to ED-54)

Alert thresholds are configured with ALERT_ERROR_RATE_THRESHOLD, ALERT_COST_PER_MESSAGE_USD and ALERT_PENDING_APPROVAL_AGE_SECONDS. Crossing one adds a Warning banner to the analytics page and logs a structured analytics.alert warning line. The evaluator is read only.

For real damage photo checks and voice transcription, set OPENAI_API_KEY or the optional provider specific VISION_API_KEY and ASR_API_KEY, plus VISION_MODEL, VISION_BASE_URL, ASR_MODEL and ASR_BASE_URL when a compatible endpoint differs from the OpenAI defaults. Leaving keys empty is safe. Vision checks record unavailable and voice uploads return 502 provider_error.

Upload a customer image or voice note first with the customer identity headers and receive a reference:

```
curl -s -X POST http://localhost:8000/api/v1/media/images \
  -H "X-Tenant-Code: aurora" -H "X-Customer-Phone: +8801711000001" \
  -H "Content-Type: image/png" --data-binary @damage.png
curl -s -X POST http://localhost:8000/api/v1/media/audio \
  -H "X-Tenant-Code: aurora" -H "X-Customer-Phone: +8801711000001" \
  -H "Content-Type: audio/wav" --data-binary @voice.wav
```

Pass the returned reference as image_ref or voice_ref on POST /webhook. voice_ref replaces text and the transcript runs through the normal pipeline. Uploads are retained for 24 hours and pruned by the worker prune path. VISION_MAX_IMAGE_BYTES and VOICE_MAX_AUDIO_BYTES cap upload size at 2 MB by default, and the nginx edge enforces a 2m client_max_body_size plus a per IP media_zone limit_req in addition to the per identity application limiter.

The generated red team suite runs with `python -m src.eval.redteam`. It writes docs/reports/redteam-report.md and updates the Generated red team attacks section in docs/reports/eval-report.md. Run it after the evaluation suite so the evaluation report contains both sections.

## 9. Incident basics

1. Check /health and the app logs (json-file driver, rotated).
2. Money path: query action_requests by status, check provider_calls, reconcile unknowns via the provider ledger GET /refunds.
3. Kill or restart is safe: intake is idempotent, the recovery sweep resumes pending money actions with their original keys.
4. Data isolation incident: treat as a release blocker, freeze deploys, audit the path, file an ED amendment.

## 10. Backups

Postgres volume: nightly pg_dump to the host, restorable test monthly. Never commit dumps. Seed data is versioned in the repository.

## 11. Evaluation, load and chaos reports

The committed reports live in `docs/reports/`: `data-cleaning-report.md` (ingestion), `eval-report.md` (39 case evaluation plus generated red team section), `redteam-report.md` (15 generated attack results), `load-test-report.md` (50 user Locust run with invariant checks) and `chaos-drill.log` (kill mid refund recovery timeline). Regenerate them with the commands in Section 2 and check each report lists failures honestly before a release. The CI evaluation job in `.github/workflows/cicd.yml` blocks the image build when the suite fails. Live deployment and rollback remain owner gated until the VPS, DNS subdomain and repository secrets are supplied.

## 12. Seed data provenance (ED-06)

The files under `data/seed/` are the fixed sample dataset this service ships with: orders.csv, events.jsonl, the three brand policies, mock_payments.py, the payments refund reference, and the incident log. They are treated as frozen inputs: never edited, never regenerated in place, and byte identical to the source material they were copied from (verified by a byte comparison at copy time, recorded in the t-v1-seed-ingestion ticket). The seed is loaded by `python -m src.cli.ingest` (and at startup when SEED_INGEST_ON_START is true), and re-loading it changes nothing: the ingestion upsert never overwrites system mutations such as a customer address change (ED-40). The cleaning report at docs/reports/data-cleaning-report.md is regenerated identically by every run over the same file.
