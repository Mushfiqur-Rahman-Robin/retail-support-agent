# t-v1-readme-demo: README and demo polish (RDM-1)

Phase: Day 3 (pending)

## Source
- PRD: U-17 (demo page), PRD Section 17 item 9 (fresh clone under 10 minutes)
- PLANNING: Day 3

## Goal
A README that takes a fresh clone to a running full stack in under 10 minutes, a demo page worth showing, and the video script for the product owner.

## Subtickets

- [ ] README verified on a fresh clone: clone, .env from example, keys, compose up, migrate, ingest, open pages, webhook curl example, tests, eval, load, mkdocs serve.
- [ ] Demo page: chat box posting to /webhook, reply rendering, action cards, confirmation quotes, language visible.
- [ ] Video script outline: system walkthrough plus one failure case (crash recovery or injection refusal).
- [ ] AI_TOOLING.md updated with the implementation phase rows (U-20).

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
