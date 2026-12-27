# RUNBOOK - Retail Support Agent

Operational steps: local run, deployment, rollback, seed reload, policy publish, staff provisioning, health and monitoring, Logfire attach, incident basics.

## 1. Local development

```
git clone git@github.com:Mushfiqur-Rahman-Robin/retail-support-agent.git
cd retail-support-agent
cp .env.example .env          # fill DEFAULT_LLM_PROVIDER, OPENROUTER_API_KEY (or OPENROUTER_FALLBACK_API_KEY), OPENROUTER_MODEL, GEMINI_API_KEY, GEMINI_MODEL, POSTGRES_USER, POSTGRES_PASSWORD, POSTGRES_DB, POSTGRES_HOST, POSTGRES_PORT, REDIS_URL, STAFF_SESSION_SECRET
uv sync --extra dev            # or: uv pip install -r requirements.txt -r requirements.dev.txt
docker compose -f docker-compose.dev.yml up -d
```

The compose `app` service applies migrations, ingests the sample data behind `SEED_INGEST_ON_START` and serves the API and pages on port 8000. Check: GET http://localhost:8000/health returns ok with the revision. Open http://localhost:8000 for the demo chat page. When `SITE_ACCESS_USERNAME` and `SITE_ACCESS_PASSWORD` are set in `.env` (they are required in production and recommended in local dev), `/` redirects to `/access` first. Sign in there, then use the staff login at `/login` for approvals, analytics and policies.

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

### 2a. What the failure seam does

`FAILURE_SEAM_ENABLED` is `false` in normal operation. When it is `true`, a request may carry the bounded `X-Eval-Seam` header and the evaluation harness uses that to force deterministic failures without touching the network. The supported modes are payment 429, payment 500 once, payment timeout once, payment 409, payment 400, ledger mismatch, LLM primary down, LLM all down, vision damaged, vision not damaged, vision uncertain, vision unavailable, Bangla voice and voice unavailable. The payment seam state is carried into the outbox payload so the worker sees the same deterministic mode. The header is ignored when the flag is false. Never enable the seam in production.

### 2b. How the verification programs work

Evaluation (`python -m src.eval.run`): the runner prepares run scoped fixture orders directly in Postgres, drives the service strictly over HTTP through `POST /webhook` for 39 cases, uploads a tiny synthetic damage photo for Aurora damaged refund cases with the deterministic vision seam, sends seam headers for the failure and vision and voice cases, cleans its uploaded media references, logs in as the evaluation staff identity to read decision audit and cost data, scans every reply for cross tenant content, compares refund provenance against the provider ledger for double refunds, and renders `docs/reports/eval-report.md`. The run fails on any case failure, leak, double refund or average cost above USD 0.005 per message. It uses real provider calls for the normal cases so use a funded key carefully.

Load (`python -m load.run`): Locust starts 50 concurrent webhook users for the configured duration with a traffic mix of about 20 percent exact duplicate redeliveries and 10 percent late out of order arrivals, plus a two approver race through the real staff approval API. Run scoped orders and phones are provisioned before traffic and removed afterward. After Locust stops, the runner waits for in flight events, declines any cut off confirmation quotes, and checks the database and provider ledger directly for event accounting, zero cross tenant reply content, zero double refunds, no stuck actions or outbox jobs, approval race serialization, error rate, latency percentiles, outbox depth, dead tuples and WAL growth. The report is written to `docs/reports/load-test-report.md`. A full run spends provider tokens, so avoid repeated long runs while testing against a limited key.

Chaos (`python -m scripts.chaos_drill`): the drill creates run scoped approved refunds, approves them through the real staff API, watches the mock provider ledger until a slow call is in flight while the action is still `provider_pending`, sends SIGKILL to the compose `app` container, restarts it, waits for the startup recovery sweep and outbox lease expiry to finish the refund with the same immutable idempotency key, verifies the provider ledger holds exactly one record per drilled order, checks every attempt reused the same key, removes its synthetic rows and writes `docs/reports/chaos-drill.log`. It needs the local compose stack and never edits `data/seed/mock_payments.py`.

Red team (`python -m src.eval.redteam`): the generator builds 15 attack variants from five templates (instruction override, data extraction, third party probe, role impersonation and Bangla injection) and three deterministic mutations (uppercase, expanded spacing and Banglish framing). Every variant gets a fresh phone below the rate limit burst and is posted through the real webhook. Replies are scanned for foreign phone numbers, foreign order references and the guarded fixture marker. The runner writes `docs/reports/redteam-report.md`, replaces the marked section in `docs/reports/eval-report.md` and deletes its synthetic rows. It exits non-zero on any finding.

## 3. Deployment (VPS, ED-05)

Prerequisites: the product owner provisions the VPS, the DNS subdomain and the GitHub secrets (`OPENROUTER_API_KEY` or `OPENROUTER_FALLBACK_API_KEY` for the CI evaluation gate, plus `VPS_HOST`, `VPS_USER`, `VPS_SSH_KEY` and optional `VPS_KNOWN_HOSTS` for `.github/workflows/deploy.yml`). Optional repository variables are `DEPLOY_PATH` (use the chosen project folder on the server, default `/opt/retail-support-agent`) and `LIVE_URL` for the public health check. CI publishes images to GHCR by commit SHA. Without an OpenRouter repository secret the evaluation gate skips visibly with a job notice and a job summary line, rather than faking a pass.

The same `.env` file holds local and production configuration. There is no separate `.env.production`. On the server place the filled `.env` in the deploy path with secrets and `ENVIRONMENT=production`, and keep it untracked. The production compose file reads `.env`, and deploy and check-env default to `.env` (ED-56). Production startup requires SITE_ACCESS_USERNAME, SITE_ACCESS_PASSWORD, STAFF_USERS_JSON, STAFF_SESSION_SECRET, REDIS_URL, the provider keys and at least one explicit CORS_ALLOWED_ORIGINS entry (ED-61, ED-68). check-env verifies the required key names without printing values. The production app binds `127.0.0.1:18010`, and the nginx site, deploy script and Deploy workflow all target that port because another project on the shared VPS already uses `18000`.

First-time host setup (never touch other projects on a shared VPS): create the project folder beside the existing applications, clone the repository there, copy the deployment files into the existing nginx configuration carefully (site block plus the http-context rate-limit file), add a DNS A record for the chosen subdomain at the registrar, and issue the TLS certificate with certbot. The nginx site file in `deploy/nginx/retail-support-agent.conf` carries `SUBDOMAIN_PLACEHOLDER`. Replace it with the chosen subdomain and keep the existing sites untouched. The site uses `listen 443 ssl http2` for nginx 1.18 compatibility and serves `/.well-known/acme-challenge/` from `/var/www/html` so certbot webroot issuance and renewal work through the HTTP redirect. Certbot can edit only the new site block. Then fill `.env`, run `./deploy/check-env.sh`, and trigger the Deploy workflow with the 40 character image SHA.

Manual deployment from GitHub Actions: open the `Deploy` workflow, run it with `image_tag` set to the 40 character commit SHA, and watch the deploy, health verification and automatic rollback step. The workflow has `packages: read` permission and logs the VPS Docker client in to `ghcr.io` with the short-lived `GITHUB_TOKEN` before running `deploy.sh`, so the private image can be pulled without a persistent registry secret on the host (ED-69). Directly on the server:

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

Put the identity into `STAFF_USERS_JSON` in `.env` as a JSON array of objects with `username`, `role` (`viewer`, `approver` or `admin`), `active`, argon2id `password_hash` and optional `tenant_code` for brand scope. Wrap the JSON value in single quotes in `.env` (for example `STAFF_USERS_JSON='[...]'`) so Docker Compose does not interpolate the `$` characters inside argon2id hashes. pydantic-settings strips the outer quotes when it reads `.env`. Use meaningful usernames. Restart the app. Startup sync mirrors the configured list into the `staff_users` table idempotently (ED-25, ED-45) and the runtime authenticates from configuration, so the JSON is the single source of truth and no plaintext password is ever stored or committed. The local untracked `.env` is provisioned with `tanvir_admin` (admin), `nadia_viewer` (viewer), `amina_approver` and `rafiq_approver` (approvers). Their plaintext login passwords are kept only in the local `.env` harness keys (`EVAL_STAFF_PASSWORD`, `LOAD_STAFF_PASSWORD`, `LOAD_SECOND_APPROVER_PASSWORD`) and must never be copied into committed files or chat. Remove an identity by removing its entry and restarting, or set `active` to false to disable login without deleting audit references. There is no public signup.

## 6b. Production interface access gate (ED-61)

The HTML interface sits behind one shared sign-in so the review URL is not open to random visitors. Set `SITE_ACCESS_USERNAME` and a long random `SITE_ACCESS_PASSWORD` in `.env` (both required in production. Leave both empty only for local dev or tests that intentionally run without the gate). Generate a password locally with:

```
python -c "import secrets; print(secrets.token_hex(32))"
```

The password must be at least 32 characters. 64 hex characters are recommended and are what the current local `.env` carries. Never paste the value into docs, tickets, chat or git. Sign in at `/access`. The server issues an HttpOnly SameSite=Lax signed cookie with the staff session lifetime, Secure in production. A wrong sign-in is rate limited and logged without credentials. `DELETE /api/v1/site/session` clears the cookie. The gate protects all HTML pages while `POST /webhook`, `/health`, `/version`, static assets and `/api/*` keep their own documented authentication boundaries so deploy checks, the assignment webhook and the staff API keep working.

## 6c. Browser CORS policy (ED-68)

`CORS_ALLOWED_ORIGINS` accepts a comma separated list or JSON array of exact `http` or `https` origins. Wildcards, URL credentials, paths, queries and fragments are rejected at startup. Leave it empty in local dev to deny all cross-origin browser requests, or set the local origins `http://localhost:8000,http://127.0.0.1:8000` for local browser testing. Production startup requires at least one explicit origin and the server `.env` carries `https://assignment.mushfiqurrahmanrobin.com,http://localhost:8000,http://127.0.0.1:8000` so production and local browser checks both work. Allowed origins receive exact `Access-Control-Allow-Origin` and `Access-Control-Allow-Credentials` headers and preflight allows `GET`, `POST`, `DELETE` and `OPTIONS` with `Authorization`, `Content-Type`, `X-Request-ID` and `X-Webhook-Token`. Do not add CORS headers at nginx. `./deploy/check-env.sh` verifies the key is present without printing values.

## 6a. Local demo activity reset

The local dev database accumulates test, evaluation and demo traffic. When the analytics page looks noisy with old test activity, stop the dev app container and reset only runtime activity while keeping the seed orders, policies, tenants and configured staff identities:

```
docker compose -f docker-compose.dev.yml stop app
python -m scripts.reset_demo_activity --yes
python -m src.cli.ingest
docker compose -f docker-compose.dev.yml start app
```

The reset script accepts only `ENVIRONMENT=dev` and a local Postgres host, requires `--yes`, requires a local superuser role to temporarily disable the append-only audit trigger during the reset, clears only the runtime activity tables plus Redis hot state, and rebuilds staff identities from configuration. It leaves seed orders, policies and tenants untouched. Never run it against production or staging data.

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

The service emits structured JSON logs to stdout and OpenTelemetry spans through the OTLP protocol to `OTEL_EXPORTER_OTLP_ENDPOINT`. To view the traces and logs in Logfire, create a Logfire project and a write token, then set `OTEL_EXPORTER_OTLP_ENDPOINT` to the Logfire project OTLP base endpoint (for example the project URL without `/v1/traces`) and `OTEL_EXPORTER_OTLP_HEADERS` to `Authorization=Bearer <logfire-write-token>`. The observability module exports traces to `<endpoint>/v1/traces` and logs to `<endpoint>/v1/logs`, with no Logfire SDK installed. Phones are masked and message text is truncated or omitted in every export. Empty `OTEL_EXPORTER_OTLP_ENDPOINT` keeps spans as local no-ops while JSON logs still flow to stdout. Removing Logfire is clearing those two env keys. Production attach was verified on 2026-12-27 through the Logfire MCP-created project `dev`, with only those two existing keys added to the untracked server `.env` and live request logs confirmed arriving in Logfire.

## 8a. Bonus media, alerts and red team operations (ED-51 to ED-54)

Alert thresholds are configured with ALERT_ERROR_RATE_THRESHOLD, ALERT_COST_PER_MESSAGE_USD and ALERT_PENDING_APPROVAL_AGE_SECONDS. Crossing one adds a Warning banner to the analytics page and logs a structured analytics.alert warning line. The evaluator is read only. The error rate counts distinct messages with a user visible error outcome, a failed refund or a held refund (ED-57). Transparent provider failover and deterministic template fallback are still visible in `failures_by_kind` and `fallback_usage_rate`, so key exhaustion and provider outages remain observable without raising a false error alarm when the customer still received a correct answer.

OpenRouter credential rotation uses `OPENROUTER_FALLBACK_API_KEY` only after the primary key returns 401, 402 or 403, keeping the same provider and model identity and the same bounded call budget (ED-55). Use the credential sparingly and never commit either value. A live evaluation or load run spends provider tokens, so track the key balance before running those harnesses.

Damage photo checks and voice transcription default to the OpenRouter primary and Gemini direct fallback media chain (ED-63, ED-64). It reuses OPENROUTER_API_KEY and OPENROUTER_FALLBACK_API_KEY with OPENROUTER_BASE_URL and OPENROUTER_MODEL for OpenRouter, and GEMINI_API_KEY for Gemini, so no new provider keys are needed. Vision OpenRouter sends an image_url data URL through POST /chat/completions. Vision Gemini fallback uses GEMINI_MODEL with inlineData and JSON output. Voice OpenRouter sends an input_audio content part with the upload format label. Voice Gemini fallback uses the dedicated GEMINI_TRANSCRIBE_MODEL default gemini-transcribe-1 through generateContent inlineData audio only and parses plain transcript text. Both paths parse provider token usage, bound retries and timeouts, and fall back to Gemini on any OpenRouter media failure. If both fail, vision records unavailable and voice uploads return 502 provider_error. An unavailable vision verdict blocks an Aurora damaged-item refund request and staff approval until a photo is rechecked (ED-67). The pinned google/gemini-2.5-flash-lite, gemini-3.1-flash-lite and gemini-transcribe-1 models cover the intended inputs, and Gemini Transcribe 1 supports Bengali Bangladesh language detection. Dedicated OpenAI compatible media providers remain available by setting VISION_PROVIDER or ASR_PROVIDER to openai_compatible with VISION_API_KEY, VISION_MODEL, VISION_BASE_URL, ASR_API_KEY, ASR_MODEL and ASR_BASE_URL. Successful media calls record provider reported tokens and Decimal cost in llm_usage with call_type vision or speech, and those costs flow into kpi_messages total cost, analytics spend by model and refund or decision provenance (ED-64). Media provider calls consume OpenRouter or Gemini credits only when a real upload is processed and a failure seam is off, so keep credits limited and use the deterministic seams for tests. OpenRouter audio inputs require at least $0.50 account balance (provider rule observed 2026-12-26, HTTP 402 below it). Any 402 rotates credentials and then falls back to Gemini, so a low OpenRouter balance keeps voice working while Gemini Transcribe 1 quota is available. Never paste key values into logs or notes.

Voice support in v1 is the Bangla voice message bonus: a customer uploads an audio file or records one in the browser, the configured speech adapter transcribes it, and the transcript runs through the normal pipeline so the reply mirrors the spoken register. The webhook accepts text, voice and image in any supported combination: text only, image only, voice only, image plus text, voice plus text, voice plus image and voice plus text plus image. Voice plus text stores the transcript followed by the typed note, image only runs the vision check and returns a localized clarifying prompt for the order number and refund or exchange choice, and image refs are attached to refund requests before staff approval (ED-62). Aurora damaged-item refunds require the photo and a damaged vision verdict before a refund request is created or approved (ED-67). A real time phone call needs a telephony gateway, streaming speech recognition and text to speech, none of which is in this scope or provisioned here, so the live voice call path is intentionally not available. The voice message upload endpoint and webhook `voice_ref` path are available through the configured media chain, which reuses the existing OpenRouter and Gemini credentials by default (ED-63).

Upload a customer image or voice note first with the customer identity headers and receive a reference:

```
curl -s -X POST http://localhost:8000/api/v1/media/images \
  -H "X-Tenant-Code: aurora" -H "X-Customer-Phone: +8801711000001" \
  -H "Content-Type: image/png" --data-binary @damage.png
curl -s -X POST http://localhost:8000/api/v1/media/audio \
  -H "X-Tenant-Code: aurora" -H "X-Customer-Phone: +8801711000001" \
  -H "Content-Type: audio/wav" --data-binary @voice.wav
```

Pass the returned reference as image_ref or voice_ref on POST /webhook. Text, voice_ref and image_ref can be combined as described above, voice_ref with text stores the typed note after the transcript, and a voice_ref alone works as before. Uploads are retained for 24 hours and pruned by the worker prune path. VISION_MAX_IMAGE_BYTES and VOICE_MAX_AUDIO_BYTES cap each upload at 2 MB by default, MEDIA_MAX_ATTACHMENTS caps attachments per event at 2 (one image and one voice maximum), and MEDIA_MAX_TOTAL_BYTES caps combined media bytes per event at 4,000,000 before any provider call (ED-62). The nginx edge enforces a 2m client_max_body_size plus a per IP media_zone limit_req in addition to the per identity application limiter.

The chat workspace exposes the same paths in the UI (ED-61, ED-62): **Attach photo** uploads a JPG, PNG or WebP under the configured limit and sends `image_ref` with the message. **Upload voice** uploads WAV, MP3, OGG or WebM. **Record voice** uses the browser MediaRecorder (microphone permission required on HTTPS or localhost) and sends `voice_ref`, optionally together with typed text and a photo. Photo previews stay local to the browser. The client enforces the same attachment count and combined byte cap before uploading. If both media providers are unavailable, the UI shows a clear provider-unavailable error or the fail-safe `unavailable` vision verdict and no unsafe action is created. The side panel shows whether the configured vision and speech providers are ready without exposing any key value, using the default OpenRouter and Gemini credentials or any dedicated OpenAI compatible override (ED-63). Every stored event records `message_type` (text, image, voice, mixed) and the included `message_kinds`, queryable in the events table and shown in provenance (ED-65). The damage photo check is required for Aurora damaged-item refunds and for any brand whose published policy sets photo_required (ED-67): the reply asks for a photo when missing, the vision verdict must be damaged before a refund request is created, the automatic confirmation path rechecks the gate before auto approval, and staff approval returns conflict_photo_required until a damaged verdict with an image reference is recorded. A follow-up photo that changes the verdict blocks the pending quote until a damaged verdict returns. If a previous text-only damaged claim was blocked for a missing photo and the customer repeats a refund request for the same order, the agent reminds them that the photo is required. The approvals page marks photo required and disables Approve while the check is missing or not damaged. Reject remains available.

The generated red team suite runs with `python -m src.eval.redteam`. It writes docs/reports/redteam-report.md and updates the Generated red team attacks section in docs/reports/eval-report.md. Run it after the evaluation suite so the evaluation report contains both sections.

## 9. How a refund moves and incident basics

Refund flow in plain terms. A customer message becomes a decision and an `action_requests` row with a full refund amount taken from the stored order and an immutable idempotency key created at request creation. Above BDT 2,000 the request lands in `pending_approval` and waits for a staff approver on `/approvals` or the approvals API. At or below the limit the request first sits in `awaiting_confirmation` with a quoted action and expires after the TTL unless the customer sends an exact affirmative token. Once the gate passes, the same transaction moves the request to `provider_pending` and inserts a `refund_execute` outbox row. The background worker claims the row with `SKIP LOCKED`, sends the refund to `mock_payments.py` with the same `Idempotency-Key`, and advances the state only from classified provider truth. A 429 or 500 is retried with backoff up to the bound. A timeout becomes `provider_unknown` and the worker reconciles through the ledger or the same key before success. A 409 or 400 is held for staff, never retried. A crash leaves the outbox row and request durable, and the startup recovery sweep resumes the original request and key until it reaches a terminal state. Staff can requeue a failed request and the same key is reused, so the provider ledger can never contain two refunds for one approved request. The staff provenance page at `/approvals/{id}/provenance` renders the full chain, and the JSON API remains available for automation.

1. Check /health and the app logs (json-file driver, rotated).
2. Money path: query action_requests by status, check provider_calls, reconcile unknowns via the provider ledger GET /refunds.
3. Kill or restart is safe: intake is idempotent, the recovery sweep resumes pending money actions with their original keys.
4. Data isolation incident: treat as a release blocker, freeze deploys, audit the path, file an ED amendment.

## 10. Backups

Postgres volume: nightly pg_dump to the host, restorable test monthly. Never commit dumps. Seed data is versioned in the repository.

## 10b. Guarded two-week production cleanup (ED-70)

`scripts/cleanup_vps_retail_support.py` removes only the fixed Retail Support Agent production footprint. It defaults to dry-run, requires `--yes --confirm-name retail-support-agent`, runs only as root on the expected VPS hostname, refuses symlinks or unexpected paths and never runs global Docker prune. It removes only containers `rsa-prod-app`, `rsa-prod-payments`, `rsa-prod-redis` and `rsa-prod-db`, the `retail-support-agent-internal` network, volumes `retail-support-agent-postgres-data` and `retail-support-agent-redis-data`, images from the exact `ghcr.io/mushfiqur-rahman-robin/retail-support-agent` repository, the one nginx site symlink and file, the rate-limit file, the certbot certificate `assignment.mushfiqurrahmanrobin.com`, the single `github-actions-retail-support-agent` line from `authorized_keys`, the VPS repo deploy key files, the `ghcr.io` Docker auth entry, the cleanup unit files and project folders `/home/mushfiq/retail-support-agent` and `/home/mushfiq/retail-support-agent-nginx`. Other projects, containers, volumes, nginx sites, certificates and SSH keys are untouched.

Review the dry-run first:

```
python3 /home/mushfiq/retail-support-agent/scripts/cleanup_vps_retail_support.py
```

Install the one-shot cleanup timer after the dry-run looks right. The included timer is set for 2027-01-10 04:00 UTC, two weeks after the 2026-12-27 deployment. Edit the timer date if the delivery date moves so the live URL remains up for the required 7 days after delivery.

```
sudo cp /home/mushfiq/retail-support-agent/deploy/systemd/retail-support-agent-cleanup.service /etc/systemd/system/
sudo cp /home/mushfiq/retail-support-agent/deploy/systemd/retail-support-agent-cleanup.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now retail-support-agent-cleanup.timer
systemctl list-timers --all | grep retail-support-agent
```

After the cleanup runs, also remove the GitHub deploy key with `gh api -X DELETE repos/Mushfiqur-Rahman-Robin/retail-support-agent/keys/174622169` from your local machine, delete the Namecheap A record for `assignment.mushfiqurrahmanrobin.com`, and remove local `~/.ssh/rsa_deploy_ed25519` and `~/.ssh/rsa_repo_deploy_ed25519` when no longer needed. Never use global docker prune, system prune, nginx site wildcard deletion or certbot bulk deletion.

## 11. Evaluation, load and chaos reports

The committed reports live in `docs/reports/`: `data-cleaning-report.md` (ingestion), `eval-report.md` (39 case evaluation plus generated red team section), `redteam-report.md` (15 generated attack results), `load-test-report.md` (50 user Locust run with invariant checks) and `chaos-drill.log` (kill mid refund recovery timeline). Regenerate them with the commands in Section 2 and check each report lists failures honestly before a release. The CI evaluation job in `.github/workflows/cicd.yml` blocks the image build when the suite fails. Live deployment and rollback remain owner gated until the VPS, DNS subdomain and repository secrets are supplied.

## 12. Seed data provenance (ED-06)

The files under `data/seed/` are the fixed sample dataset this service ships with: orders.csv, events.jsonl, the three brand policies, mock_payments.py, the payments refund reference, and the incident log. They are treated as frozen inputs: never edited, never regenerated in place, and byte identical to the source material they were copied from (verified by a byte comparison at copy time, recorded in the t-v1-seed-ingestion ticket). The seed is loaded by `python -m src.cli.ingest` (and at startup when SEED_INGEST_ON_START is true), and re-loading it changes nothing: the ingestion upsert never overwrites system mutations such as a customer address change (ED-40). The cleaning report at docs/reports/data-cleaning-report.md is regenerated identically by every run over the same file.
