# t-v1-release: CI v2, deploy, rollback (REL-1)

Phase: Day 3 (complete)

## Source
- PRD: FR-22, R6, ED-29
- PLANNING: Day 3

## Goal
The evaluation gate in CI, image publish by SHA, live deployment on the VPS subdomain, and a demonstrated rollback.

## Subtickets

- [x] CI v2: eval job runs the suite against a composed stack with the OPENROUTER_API_KEY or OPENROUTER_FALLBACK_API_KEY secret, blocks the release pipeline on failure, skips visibly without a secret. Evidence: .github/workflows/cicd.yml eval job starts Postgres and Redis services, creates ephemeral eval staff, starts mock payments and app with failure seam, runs python -m src.eval.run, accepts either OpenRouter repository secret (ED-55), skips with notice and job summary when neither is present, build needs eval.
- [x] Production environment convention uses the single .env file in deploy and check-env, not .env.production (ED-56), and check-env also requires SITE_ACCESS_USERNAME, SITE_ACCESS_PASSWORD and CORS_ALLOWED_ORIGINS (ED-61, ED-68). Evidence: docker-compose.prod.yml env_file .env, deploy/deploy.sh --env-file ${DEPLOY_PATH}/.env, deploy/check-env.sh default .env accepting either OpenRouter credential and the interface gate and CORS keys, tests/unit/test_architecture.py::test_production_uses_the_single_repository_env_file.
- [x] deploy.yml: manual workflow with image tag input, SSH deploy, health check, automatic rollback to the previous tag on health failure, and short-lived private GHCR pull login (ED-69). Evidence: .github/workflows/deploy.yml validates 40 character tag, configures SSH, grants packages: read, logs remote Docker in to ghcr.io with GITHUB_TOKEN over SSH, captures previous tag, passes DEPLOY_PATH to deploy/deploy.sh, verifies local and optional LIVE_URL health revision, confirms automatic rollback and explicitly restores the previous tag with UPDATE_PREVIOUS_REVISION=false only when needed. deploy/deploy.sh rolls back non-recursively on both start failure and health failure and records the previous revision only after a healthy deploy, so a rejected tag never overwrites .previous_revision. tests/shell/test_deploy_rollback.sh passes the health failure, start failure and explicit restore paths. YAML parsed with PyYAML.
- [x] Image publish to GHCR by commit SHA from CI is pullable on the host through the short-lived Deploy workflow token login. Evidence: main CI run 52077464892 published e1c2cbb, Deploy run 52078014746 pulled it on the VPS and deployed it.
- [x] deploy/deploy.sh executed on the host: pull, migrate, health check, switch, verify /health revision. Evidence: Deploy run 52078014746 deployed main e1c2cbb, four rsa-prod containers healthy, /health returned status ok, revision e1c2cbbc13f81977bd35108f300912790a80eb9f, database ok and redis ok. Follow-up Deploy run 52081970959 deployed main 55361e1 with guarded cleanup and telemetry masking fix and live /health reported revision 55361e1552c34014adeb6afcbefb0ba45ebe4a37. UI six character revision Deploy run 52086826465 deployed main bf53e41 and live /health reported revision bf53e4118fc856a37d7bf1cc918effe4c93e152a while the UI status showed bf53e4.
- [x] Rollback drill: redeploy the previous healthy tag once, verify health and revision, document in the runbook and owner actions. Evidence: Deploy run 52078206784 deployed previous known good cc8695e and live /health reported revision cc8695e305e67fd94ab15cc34c862652f55ef4de. Restore Deploy run 52078333890 redeployed e1c2cbb and live /health reported revision e1c2cbb. previous_revision now records cc8695e305e67fd94ab15cc34c862652f55ef4de.
- [x] Live URL up with TLS on the subdomain. Evidence: https://assignment.mushfiqurrahmanrobin.com serves the production app, Let's Encrypt certificate CN assignment.mushfiqurrahmanrobin.com valid 2026-12-27 to 2027-03-27, nginx site proxies to 127.0.0.1:18010, HTTP redirects 301 to HTTPS, /access returns 200 and / redirects 303 to /access?next=%2F.
- [x] The product owner adds the OPENROUTER_API_KEY or OPENROUTER_FALLBACK_API_KEY repository secret before this task. Evidence: OPENROUTER_API_KEY repository secret present, live 39 case evaluation gate passed in CI runs 52077464892 and 52076033856.

## Out of scope
- Bonus stretch work.

## Edge cases
- Migration failure during deploy: abort before switching, old version keeps serving.
- Health check failure after switch: automatic rollback.

## Verification
- [x] CI green including the eval gate on the released SHA. Evidence: main CI run 52077464892 green on e1c2cbb including the live 39 case evaluation gate, lint, types, security, tests, docs and GHCR publish. Dev CI run 52077449463 also green on e1c2cbb.
- [x] Live /health reports the revision. Evidence: https://assignment.mushfiqurrahmanrobin.com/health reported status ok, revision e1c2cbbc13f81977bd35108f300912790a80eb9f, database ok and redis ok after deploy and after restore.
- [x] Rollback demonstrated and documented. Evidence: Deploy run 52078206784 deployed cc8695e and verified health revision, restore run 52078333890 returned to e1c2cbb and verified health revision.

## Definition of Done
- [x] All subticket checkboxes checked with evidence
- [x] A failing evaluation demonstrably blocks a release: the CI build job depends on the evaluation job and run 51962893864 failed the evaluation gate before publication, while the final main run 52077464892 passed the live gate before publishing e1c2cbb.
