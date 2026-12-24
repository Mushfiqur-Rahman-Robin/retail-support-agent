# t-v1-docker-ci: Docker, IaC and CI v1 (DOCK-1)

Phase: Day 0 (current phase)

## Source
- PRD: FR-21, U-16, R6, ED-05, ED-29
- PLANNING: DOCK-1

## Goal
Infrastructure as code: a pinned multi stage Dockerfile, dev and prod compose stacks, deploy and rollback scripts with an nginx edge, and CI v1 (lint, types, security, tests, docs build, image build and publish). CI v2 (eval gate) lands with the release task.

## Subtickets

### Subticket 1 - Dockerfile and compose
- [ ] Multi stage Dockerfile: uv install stage, slim runtime stage, non-root user, no build tools in the final image.
- [ ] docker-compose.dev.yml: postgres 16 pinned, redis pinned, mock-payments service running data/seed/mock_payments.py, app service with migrations then uvicorn.
- [ ] docker-compose.prod.yml: named project, internal network, 127.0.0.1 app port only, no published database or redis ports, log rotation, memory limits, IMAGE_TAG required, healthchecks.
- [ ] .dockerignore keeps the image lean (tests, docs, caches excluded, src, frontend, data/seed, pyproject included).
- [ ] The empty root docker-compose.yml removed in favor of the two required files (U-11).
Evidence: Dockerfile, both compose files, .dockerignore.

### Subticket 2 - Deploy IaC
- [ ] deploy/nginx site: TLS termination notes, proxy to app, security headers.
- [ ] deploy/deploy.sh: takes IMAGE_TAG, pulls, migrates, health checks, auto rollback on failure.
- [ ] deploy/rollback.sh: redeploy previous tag.
- [ ] deploy/check-env.sh: required keys present without printing values.
Evidence: deploy/ files.

### Subticket 3 - CI v1 (ED-29)
- [ ] cicd.yml: lint (ruff check, ruff format --check), types (mypy, pyright), security (bandit, vulture, pip-audit), tests (unit in CI, integration with postgres and redis services), docs (mkdocs build --strict), image build and publish to GHCR by SHA.
- [ ] No eval job yet: it lands with the suite (honest sequencing, PLANNING Day 3).
Evidence: .github/workflows/cicd.yml.

## Out of scope
- The evaluation job and deploy.yml (t-v1-release).
- Actual server provisioning (product owner provides the VPS and subdomain, ED-05).

## Edge cases
- GHCR publish uses the built-in GITHUB_TOKEN, no extra secret needed.
- The eval job needs OPENROUTER_API_KEY as a repository secret before Day 3 (product owner action item).

## Verification
- [ ] docker build succeeds and the image runs /health.
- [ ] docker compose -f docker-compose.dev.yml up starts the full dev stack.
- [ ] CI v1 green on the pushed SHA.

## Definition of Done
- [ ] All subticket checkboxes checked with evidence
- [ ] The two required compose files exist and parse
- [ ] No secrets in any IaC file
