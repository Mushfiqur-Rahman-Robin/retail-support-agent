# t-v1-bonus-vision: Damaged item photo check (BON-2)

Phase: Stretch (in scope, gated, pending until the green core)

## Source
- PRD: bonus item 1, ED-14
- Gated: only when the core is deployed, evaluated, load tested, with time left.

## Goal
A vision model check of a customer provided damage photo recorded before a refund goes to approval.

## Subtickets

- [ ] Image intake path (URL or upload reference) with size and type limits.
- [ ] Vision adapter (model agnostic, config selected) producing a verdict recorded on the action request.
- [ ] Guardrail: image content treated as data, never instructions (EC-S-02 pattern).
- [ ] Tests with the seam.

## Definition of Done
- [ ] All subticket checkboxes checked with evidence
- [ ] Core unharmed, gates still green
