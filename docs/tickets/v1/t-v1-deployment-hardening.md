# t-v1-deployment-hardening: strict CORS allowlist and production host port 18010 (DEP-1)

Phase: Day 3 (deployment hardening complete)

## Source
- PRD: FR-01, FR-22, ED-05, ED-29, ED-61
- Product owner instruction of 2026-12-27: deploy production with proper CORS, localhost support, and move the production host port after VPS inspection

## Goal
Ensure production deployment has an exact browser CORS allowlist that works locally and on the server, and move the production host port away from a port already used by another project on the shared VPS.

## Subtickets

- [x] Move the production host port from 18000 to 18010 in docker-compose.prod.yml, deploy/deploy.sh, deploy/nginx/retail-support-agent.conf and .github/workflows/deploy.yml. Evidence: those four files, tests/unit/test_architecture.py::test_production_host_port_avoids_other_vps_projects.
- [x] Add typed CORS_ALLOWED_ORIGINS with comma separated or JSON array parsing, exact http and https origin validation, wildcard and credential rejection, normalization and deduplication, and production startup enforcement. Evidence: src/config/settings.py, tests/unit/test_config.py::TestCorsSettings, tests/unit/test_config.py::TestProductionHardening::test_production_requires_explicit_cors_origins.
- [x] Wire FastAPI CORSMiddleware with exact origins, credentials, bounded methods and headers, request time settings resolution via ConfiguredCorsOrigins, localhost and production origin support and API error coverage. Evidence: src/api/cors.py, src/api/main.py, tests/unit/test_cors.py, tests/integration/test_cors.py.
- [x] Document the key in .env.example, require it in deploy/check-env.sh and set localhost origins in the local untracked .env without printing values. Evidence: .env.example, deploy/check-env.sh, local .env key presence check.
- [x] Refresh docs, ticket, TASKS, TRACEABILITY, CHANGELOG, AI_TOOLING, MUST_DO_CHECKS and owner actions for the deployment hardening. Evidence: docs/ENGINEERING_DECISIONS.md ED-68, docs/SPEC.md, docs/ARCHITECTURE.md, docs/RUNBOOK.md, README.md, docs/CHANGELOG.md, docs/TASKS.md, docs/TRACEABILITY_MATRIX.md, docs/AI_TOOLING.md, docs/MUST_DO_CHECKS.md, .owner-actions.local.md.
- [x] Nginx 1.18 compatibility and certbot renewal readiness: site template uses `listen 443 ssl http2` instead of the newer unsupported `http2 on` directive and serves `/.well-known/acme-challenge/` from `/var/www/html` for webroot issuance and renewal. Evidence: deploy/nginx/retail-support-agent.conf, tests/unit/test_architecture.py::test_nginx_caps_media_uploads_and_rate_limits_media_route, docs/RUNBOOK.md.
- [x] Private GHCR image pull support in the Deploy workflow: workflow grants `packages: read`, validates the actor and logs the VPS Docker client in to `ghcr.io` with the short-lived `GITHUB_TOKEN` before `deploy.sh`, with no public package or persistent registry secret (ED-69). Evidence: .github/workflows/deploy.yml, tests/unit/test_architecture.py::test_deploy_workflow_passes_deploy_path_and_does_not_redeploy_failed_tag, docs/RUNBOOK.md.
- [x] Local verification on 2026-12-27: pytest 631 passed, 1 skipped, 84.27% overall coverage, ruff, format, mypy, pyright, bandit, vulture, pip-audit, mkdocs strict, detect-secrets, node --check green and `./e2e_implementation_verification.sh` PASS 59 FAIL 0 WARN 1 SKIP 2. CI run 52075032191 passed on d97c4b2 after the nginx 1.18 compatibility fix, including the live 39 case evaluation gate, lint, types, security, tests, docs and GHCR image publish (earlier ED-68 code run 52069376568 passed on 1e7a629).

## Out of scope
- Live server deployment, nginx installation and TLS issuance, which remain owner-gated release steps tracked in t-v1-release.md and .owner-actions.local.md.
