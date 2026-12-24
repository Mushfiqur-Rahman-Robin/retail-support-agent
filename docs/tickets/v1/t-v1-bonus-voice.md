# t-v1-bonus-voice: Bangla voice message (BON-3)

Phase: Stretch (in scope, gated, pending until the green core)

## Source
- PRD: bonus item 2, ED-14
- Gated: only when the core is deployed, evaluated, load tested, with time left.

## Goal
A Bangla voice message handled like text through an ASR adapter before the normal pipeline.

## Subtickets

- [ ] Audio intake path with format and size limits.
- [ ] ASR adapter (model agnostic, config selected) producing text, then the normal pipeline.
- [ ] Language register preserved for the reply (the reply mirrors the transcribed language).
- [ ] Tests with the seam.

## Definition of Done
- [ ] All subticket checkboxes checked with evidence
- [ ] Core unharmed, gates still green
