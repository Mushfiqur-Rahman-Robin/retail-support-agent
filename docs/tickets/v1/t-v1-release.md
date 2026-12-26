# t-v1-release: CI v2, deploy, rollback (REL-1)

Phase: Day 3 (pending owner gates only)

## Source
- PRD: FR-22, R6, ED-29
- PLANNING: Day 3

## Goal
The evaluation gate in CI, image publish by SHA, live deployment on the VPS subdomain, and a demonstrated rollback.

## Subtickets

- [x] CI v2: eval job runs the suite against a composed stack with the OPENROUTER_API_KEY or OPENROUTER_FALLBACK_API_KEY secret, blocks the release pipeline on failure, skips visibly without a secret. Evidence: .github/workflows/cicd.yml eval job starts Postgres and Redis services, creates ephemeral eval staff, starts mock payments and app with failure seam, runs python -m src.eval.run, accepts either OpenRouter repository secret (ED-55), skips with notice and job summary when neither is present, build needs eval
- [x] Production environment convention uses the single .env file in deploy and check-env, not .env.production (ED-56), and check-env also requires SITE_ACCESS_USERNAME and SITE_ACCESS_PASSWORD (ED-61). Evidence: docker-compose.prod.yml env_file .env, deploy/deploy.sh --env-file ${DEPLOY_PATH}/.env, deploy/check-env.sh default .env accepting either OpenRouter credential and the interface gate keys, tests/unit/test_architecture.py::test_production_uses_the_single_repository_env_file
- [x] deploy.yml: manual workflow with image tag input, SSH deploy, health check, automatic rollback to the previous tag on health failure. Evidence: .github/workflows/deploy.yml validates 40 character tag, configures SSH, captures previous tag, passes DEPLOY_PATH to deploy/deploy.sh, verifies local and optional LIVE_URL health revision, confirms automatic rollback and explicitly restores the previous tag with UPDATE_PREVIOUS_REVISION=false only when needed. deploy/deploy.sh rolls back non-recursively on both start failure and health failure and records the previous revision only after a healthy deploy, so a rejected tag never overwrites .previous_revision. tests/shell/test_deploy_rollback.sh passes the health failure, start failure and explicit restore paths. YAML parsed with PyYAML
- [ ] Image publish to GHCR by commit SHA from CI v1 (already building) verified pullable on the host. (owner gate: requires push approval plus VPS host access)
- [ ] deploy/deploy.sh executed on the host: pull, migrate, health check, switch, verify /health revision. (owner gate: VPS host, DNS subdomain and deploy secrets not provided)
- [ ] Rollback drill: redeploy the previous tag once, verify health and revision, document in the runbook. (owner gate: needs live deployed host)
- [ ] Live URL up with TLS on the subdomain (product owner provides host and DNS, ED-05). (owner gate: VPS and DNS owner input)
- [ ] The product owner adds the OPENROUTER_API_KEY or OPENROUTER_FALLBACK_API_KEY repository secret before this task. (owner gate: repository secret)

## Out of scope
- Bonus stretch work.

## Edge cases
- Migration failure during deploy: abort before switching, old version keeps serving.
- Health check failure after switch: automatic rollback.

## Verification
- [ ] CI green including the eval gate on the released SHA. (owner gate: push approval and OPENROUTER_API_KEY or OPENROUTER_FALLBACK_API_KEY repository secret)
- [ ] Live /health reports the revision. (owner gate: live deployment not performed)
- [ ] Rollback demonstrated and documented. (owner gate: live rollback drill blocked on VPS)

## Definition of Done
- [ ] All subticket checkboxes checked with evidence
- [ ] A failing evaluation demonstrably blocks a release (owner gate: needs CI run on pushed SHA, job wiring added in .github/workflows/cicd.yml)
