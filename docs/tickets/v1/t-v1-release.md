# t-v1-release: CI v2, deploy, rollback (REL-1)

Phase: Day 3 (pending)

## Source
- PRD: FR-22, R6, ED-29
- PLANNING: Day 3

## Goal
The evaluation gate in CI, image publish by SHA, live deployment on the VPS subdomain, and a demonstrated rollback.

## Subtickets

- [ ] CI v2: eval job runs the suite against a composed stack with the OPENROUTER_API_KEY secret, blocks the release pipeline on failure, skips visibly without the secret.
- [ ] deploy.yml: manual workflow with image tag input, SSH deploy, health check, automatic rollback to the previous tag on health failure.
- [ ] Image publish to GHCR by commit SHA from CI v1 (already building) verified pullable on the host.
- [ ] deploy/deploy.sh executed on the host: pull, migrate, health check, switch, verify /health revision.
- [ ] Rollback drill: redeploy the previous tag once, verify health and revision, document in the runbook.
- [ ] Live URL up with TLS on the subdomain (product owner provides host and DNS, ED-05).
- [ ] The product owner adds the OPENROUTER_API_KEY repository secret before this task.

## Out of scope
- Bonus stretch work.

## Edge cases
- Migration failure during deploy: abort before switching, old version keeps serving.
- Health check failure after switch: automatic rollback.

## Verification
- [ ] CI green including the eval gate on the released SHA.
- [ ] Live /health reports the revision.
- [ ] Rollback demonstrated and documented.

## Definition of Done
- [ ] All subticket checkboxes checked with evidence
- [ ] A failing evaluation demonstrably blocks a release
