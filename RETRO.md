# Retrospective and handover notes (RET-1)

Date: 2026-12-27
Project: Retail Support Agent (Aurora, ByteKart, GreenLeaf)
Live URL: https://assignment.mushfiqurrahmanrobin.com
Deployed revision: 55361e1 (main docs at 7bab6ae)

## What recurred

1. Requirement drift between source policy and implementation. The Aurora damage photo gate was first treated as advisory and later aligned with the source policy as a hard gate at intake, quoted confirmation and staff approval (ED-67). Root cause: interpreting a policy hint as advisory without checking the source data pack and delivery checklist. Action: treat source policy text as acceptance criteria and lock it with tests, done (owner: engineering, status: closed with ED-67 and regression tests).
2. Deployment assumptions hidden until discovery. Port 18000 was already used by another VPS project and nginx 1.18 rejected the newer `http2 on` directive. Root cause: host assumptions were not checked before composing deployment files. Action: read-only host discovery before deploy, move to port 18010 and test nginx 1.18 compatibility, done (owner: engineering, status: closed with ED-68 and architecture tests).
3. Missing browser CORS boundary. The same-origin UI did not need CORS, but there was no explicit policy or validation. Root cause: implicit same-origin assumption. Action: exact allowlist with localhost and production origins, wildcard rejection and production enforcement, done (owner: engineering, status: closed with ED-68 and integration tests).
4. Private GHCR pull blocker. The VPS could not pull the private image anonymously. Root cause: registry visibility checked only at deploy time. Action: Deploy workflow uses short-lived `GITHUB_TOKEN` with `packages: read` over SSH, done (owner: engineering, status: closed with ED-69).
5. Log masking of generated identifiers. CI found a random request id containing a phone-like digit substring that was masked inside logs. Root cause: phone pattern applied to identifier fields. Action: skip masking for generated request, trace and span ids while keeping free text masked, done (owner: engineering, status: closed with ED-71 and unit test).
6. Stale committed reports. Evaluation, red team and load reports were prior-tree evidence until the final run. Root cause: credit-saving policy during rapid iterations. Action: final live run on the release tree regenerated evaluation 39/39, red team 15/15 and load 3415 requests with zero failures and all invariants passing, done (owner: engineering, status: closed 2026-12-27).

## Standing lessons folded into MUST_DO_CHECKS

- Inspect shared host ports, nginx version and existing services before deployment.
- Keep CORS allowlists exact and application owned, never wildcard with credentials.
- Keep generated telemetry identifiers out of phone masking.
- Use an allowlisted, dry-run cleanup helper and never global Docker prune or wildcard deletion.
- Verify live health, rollback and restore before calling deployment done.

## Ownership transfer notes

- VPS: `207.180.195.234`, host `vmi2682957.contaboserver.net`, user `mushfiq`, project folder `/home/mushfiq/retail-support-agent`, app bound to `127.0.0.1:18010`, nginx site `retail-support-agent.conf`, certificate `assignment.mushfiqurrahmanrobin.com`.
- DNS: Namecheap A record for `assignment.mushfiqurrahmanrobin.com` pointing to the VPS IP.
- GitHub: repository `Mushfiqur-Rahman-Robin/retail-support-agent`, main and dev at `7bab6ae`, repository secrets by name only `OPENROUTER_API_KEY`, `VPS_HOST`, `VPS_USER`, `VPS_SSH_KEY`, `VPS_KNOWN_HOSTS`, variables `DEPLOY_PATH` and `LIVE_URL`, read-only repository deploy key id `174622169` for the VPS.
- Logfire: project `dev` under organization `mushfiq`, connected through OTLP endpoint and write token stored only in the untracked server `.env`, production logs and HTTP request spans verified arriving through the Logfire MCP query.
- Provider keys by name only: `OPENROUTER_API_KEY`, optional `OPENROUTER_FALLBACK_API_KEY`, `GEMINI_API_KEY` in the untracked server `.env`.
- Staff and interface access: `STAFF_USERS_JSON`, `SITE_ACCESS_USERNAME`, `SITE_ACCESS_PASSWORD` in the untracked server `.env`, values never stored in tracked files.
- Cleanup: allowlisted script `scripts/cleanup_vps_retail_support.py` with one-shot systemd timer active, next run 2027-01-10 04:00 UTC. Manual after cleanup: remove GitHub deploy key `174622169`, Namecheap A record and local SSH keys.
- Operational contacts: product owner controls VPS, DNS, GitHub and provider accounts.
- Runbook gaps found in practice and now documented: nginx 1.18 `listen 443 ssl http2`, certbot webroot ACME location, private GHCR workflow login, safe two-week cleanup and Logfire OTLP attach.

## Open owner items

- Record the walkthrough video of 5 minutes or less using `docs/VIDEO_SCRIPT.md`.
- Keep the live URL up 7 days after delivery and adjust the cleanup timer if the delivery date moves.
- Optional Logfire dashboards beyond the automatic telemetry attach.
- Tag and branch protection, backup schedule and external cleanup reminders were explicitly skipped by the product owner.
