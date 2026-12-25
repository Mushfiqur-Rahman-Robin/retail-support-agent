# t-v1-readme-demo: README and demo polish (RDM-1)

Phase: Day 3 (pending)

## Source
- PRD: U-17 (demo page), PRD Section 17 item 9 (fresh clone under 10 minutes)
- PLANNING: Day 3

## Goal
A README that takes a fresh clone to a running full stack in under 10 minutes, a demo page worth showing, and the video script for the product owner.

## Subtickets

- [ ] README verified on a fresh clone: clone, .env from example, keys, compose up, migrate, ingest, open pages, webhook curl example, tests, eval, load, mkdocs serve.
- [x] Demo page: chat box posting to /webhook, reply rendering, action cards, confirmation quotes, language visible. Evidence: frontend/templates/index.html, frontend/static/app.js DOM safe rendering with language badge, status, duplicate, policy version, decision id and action cards, tests/integration/test_analytics.py page smoke and live curl check pending fresh clone run
- [x] Video script outline: system walkthrough plus one failure case (crash recovery or injection refusal). Evidence: docs/VIDEO_SCRIPT.md covers lookup, isolation, safety, staff approval, analytics, chaos drill failure case and close
- [x] AI_TOOLING.md updated with the implementation phase rows (U-20). Evidence: docs/AI_TOOLING.md includes Day 2 and Day 3 rows, reply budget correction, load and chaos live findings

## Out of scope
- The video recording itself (product owner).

## Edge cases
- README must not assume pre-existing knowledge, every command copyable.

## Verification
- [ ] Timed fresh-clone run under 10 minutes.
- [ ] Demo page usable with the seed events.

## Definition of Done
- [ ] All subticket checkboxes checked with evidence
- [ ] The timed run recorded in the PR
