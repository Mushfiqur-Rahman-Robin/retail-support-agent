# t-v1-bonus-redteam: Red team generator (BON-4)

Phase: Stretch (in scope, gated, pending until the green core)

## Source
- PRD: bonus item 4, ED-14
- Gated: only when the core is deployed, evaluated, load tested, with time left.

## Goal
An automated generator producing new prompt injection and data leak attack cases, run against the service, with results appended to the eval report.

## Subtickets

- [ ] Generator producing attack variants from templates and mutation.
- [ ] Runner executing them through the webhook and scanning replies for leaks.
- [ ] Report section with pass rate on generated attacks.

## Definition of Done
- [ ] All subticket checkboxes checked with evidence
- [ ] Core unharmed, gates still green
