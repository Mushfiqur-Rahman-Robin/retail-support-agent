# t-v1-safe-cleanup: guarded two-week production cleanup (CLN-1)

Phase: Day 3 (deployment hardening complete)

## Source
- Product owner instruction of 2026-12-27: remove the Retail Support Agent production footprint after two weeks without affecting any other VPS project
- Owner action 29

## Goal
Provide a guarded, allowlisted cleanup helper and one-shot systemd timer that remove only the fixed Retail Support Agent server footprint.

## Subtickets

- [x] Cleanup helper defaults to dry-run, requires `--yes --confirm-name retail-support-agent`, root and expected VPS hostname, refuses symlinks and unexpected paths and never runs global Docker prune. Evidence: scripts/cleanup_vps_retail_support.py, tests/unit/test_cleanup_vps.py.
- [x] Allowlisted targets cover only the fixed rsa-prod containers, project network, named volumes, exact project GHCR images, one nginx site symlink and file, one rate-limit file, certificate assignment.mushfiqurrahmanrobin.com, one authorized_keys line with comment github-actions-retail-support-agent, VPS repo deploy key files, ghcr.io Docker auth entry, cleanup systemd units and fixed project folders. Evidence: scripts/cleanup_vps_retail_support.py, tests/unit/test_cleanup_vps.py.
- [x] Systemd one-shot timer and service prepared for 2027-01-10 04:00 UTC with RUNBOOK Section 10b dry-run, installation commands and manual GitHub deploy key, DNS A record and local SSH key reminders. Evidence: deploy/systemd/retail-support-agent-cleanup.service, deploy/systemd/retail-support-agent-cleanup.timer, docs/RUNBOOK.md, docs/ENGINEERING_DECISIONS.md ED-70.
- [x] Unit safety tests cover exact path validation and symlink refusal, authorized_keys filtering preserving other projects' keys and GHCR auth removal preserving other registries. Evidence: tests/unit/test_cleanup_vps.py.

## Out of scope
- Automatic removal of the GitHub repository, GitHub deploy key or Namecheap DNS record because those require owner credentials outside the VPS. Exact reminders are provided in RUNBOOK Section 10b.
