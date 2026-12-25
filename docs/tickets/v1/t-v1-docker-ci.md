# t-v1-docker-ci: Docker, IaC and CI v1 (DOCK-1)

Phase: Day 0 (complete)

## Source
- PRD: FR-22, U-16, R6, ED-05, ED-29
- PLANNING: DOCK-1

## Goal
Infrastructure as code: a pinned multi stage Dockerfile, dev and prod compose stacks, deploy and rollback scripts with an nginx edge, and CI v1 (lint, types, security, tests, docs build, image build and publish). CI v2 (eval gate) lands with the release task.

## Subtickets

### Subticket 1 - Dockerfile and compose
- [x] Multi stage Dockerfile: uv install stage, slim runtime stage, non-root user, no build tools in the final image.
- [x] docker-compose.dev.yml: postgres 16 pinned, redis pinned, mock-payments service running data/seed/mock_payments.py, app service with migrations then uvicorn.
- [x] docker-compose.prod.yml: named project, internal network, 127.0.0.1 app port only, no published database or redis ports, log rotation, memory limits, IMAGE_TAG required with :? guards, healthchecks, and APP_REVISION injected from IMAGE_TAG for the deploy health revision match. Production reads the single untracked `.env` file (ED-56). Evidence: docker-compose.prod.yml env_file .env, tests/unit/test_architecture.py::test_production_uses_the_single_repository_env_file
- [x] .dockerignore keeps the image lean (tests, docs, caches, .agents, .secrets.baseline excluded, with src, frontend, data/seed, pyproject included).
- [x] The empty root docker-compose.yml removed in favor of the two required files (U-11).
Evidence: Dockerfile, both compose files, .dockerignore.

### Subticket 2 - Deploy IaC
- [x] deploy/nginx site: TLS termination notes, proxy to app, security headers, rate limit zone in a separate http-context snippet file.
- [x] deploy/deploy.sh: takes IMAGE_TAG, pulls, starts postgres and redis before migrating, health checks with revision match, records the previous revision for rollback, auto rollback on failure.
- [x] deploy/rollback.sh: redeploys the recorded previous tag or an explicit one.
- [x] deploy/check-env.sh: required keys present without printing values.
Evidence: deploy/ files.

### Subticket 3 - CI v1 (ED-29)
- [x] cicd.yml: lint (ruff check, ruff format --check), types (mypy, pyright), security (bandit, vulture, pip-audit, detect-secrets), tests (unit in CI, integration with postgres and redis services plus a migration step), docs (mkdocs build --strict), image build and publish to GHCR by SHA with API-verified action pins.
- [x] No eval job yet at Day 0: it lands with the suite (honest sequencing, PLANNING Day 3, visible NOTE in the workflow, now added in t-v1-release as the eval job in cicd.yml).
Evidence: .github/workflows/cicd.yml.

## Out of scope
- The evaluation job and deploy.yml (t-v1-release).
- Actual server provisioning (product owner provides the VPS and subdomain, ED-05).

## Edge cases
- GHCR publish uses the built-in GITHUB_TOKEN, no extra secret needed.
- The eval job needs OPENROUTER_API_KEY as a repository secret before Day 3 (product owner action item).

## Verification
- [x] docker build attempted at the Day 0 state: fails on the missing alembic.ini exactly as documented (Day 1 inputs land with t-v1-data-layer and t-v1-seed-ingestion). Full green build is verified in the t-v1-data-layer gate.
- [x] docker compose config validates both files (prod validated with placeholder envs, proving the :?required guards).
- [x] CI v1 green on the pushed SHA. Evidence: GitHub Actions run 51664158238 on dev HEAD 817903a, all six jobs success (lint, types, security, tests with coverage gate, docs strict, image build and GHCR push).
- [x] Local dev container smoke on the Day 1 completion tree: image builds, migrations and idempotent seeded ingestion run at startup, all four services become healthy, /health reports ok with database and Redis ok, /version reports the revision, and the security headers are present.
- [x] Production compose startup ingestion smoke on the final audit tree: docker compose config resolves SEED_INGEST_ON_START to true for unset and blank values and to false when set to false, and the built image ran idempotent ingestion for unset, blank and true states while skipping ingestion for false. Evidence: temp prod compose config checks and docker run image smoke on 2026-12-25, tests/unit/test_architecture.py guards the quoted compose default, docker-compose.prod.yml app service command and environment.

## Definition of Done
- [x] All subticket checkboxes checked with evidence
- [x] The two required compose files exist and parse
- [x] No secrets in any IaC file (detect-secrets green, CI placeholders carry allowlist pragmas)
