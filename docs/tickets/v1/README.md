# Tickets - v1

One ticket per TASKS.md task. A task is done only when its ticket's subtickets and Definition of Done are all checked with evidence in the same change that implements it. Tickets are never ticked later in a separate change.

## Coverage map (task to ticket to requirements)

| Task | Ticket | PRD coverage |
|---|---|---|
| DOCS-1 | t-v1-docs.md | Doc set for FR-01 to FR-26, U-01 to U-20 |
| TOOL-1 | t-v1-tooling.md | U-09, U-10, U-11, U-15 |
| DOCK-1 | t-v1-docker-ci.md | FR-22, U-16, R6 |
| CFG-1 | t-v1-config.md | ED-24 config surface (U-09, U-11 mechanism), SPEC 18 |
| DATA-1 | t-v1-data-layer.md | FR-02, FR-19, ED-02, ED-19, ED-34 |
| SEED-1 | t-v1-seed-ingestion.md | FR-05, EC-D-01 to EC-D-12 |
| WEB-1 | t-v1-webhook-intake.md | FR-01, FR-02, FR-03, FR-04, EC-M, EC-I intake parts |
| LLM-1 | t-v1-llm-layer.md | FR-13, FR-14, FR-17, U-01, U-06, ED-21, ED-22 |
| LOOK-1 | t-v1-lookup-templates.md | FR-06, FR-10, EC-A-08, EC-A-09 |
| OBS-1 | t-v1-observability.md | FR-23, U-07, ED-36 |
| ACT-1 | t-v1-actions.md | FR-07, FR-08, FR-10, ED-16, EC-A |
| MNY-1 | t-v1-money.md | FR-09, FR-12, R1, R2, ED-23, ED-26, EC-Y |
| STF-1 | t-v1-staff-approvals.md | FR-11, FR-25, ED-25, EC-Y-14 to EC-Y-17 |
| GRD-1 | t-v1-guardrails.md | FR-16, U-02, EC-S-01, EC-S-02, EC-S-09 |
| POL-1 | t-v1-policy.md | FR-14, R4, ED-09, ED-10, EC-P |
| CCH-1 | t-v1-cache-limits.md | U-03, U-04, ED-32, ED-33, EC-C-07 |
| ANL-1 | t-v1-analytics.md | FR-19, FR-23, FR-24, R5 |
| EVL-1 | t-v1-eval.md | FR-20, S8, ED-28 |
| LOD-1 | t-v1-load.md | FR-21, R3 |
| REL-1 | t-v1-release.md | FR-22, R6, ED-29 |
| CMP-1 | t-v1-companion.md | D1 to D5 |
| RDM-1 | t-v1-readme-demo.md | U-17 (demo page), PRD Section 17 item 9 |
| BON-1..4 | t-v1-bonus-*.md | Bonus backlog, ED-14 |
| ACC-1 | t-v1-access-media-ui.md | ED-61, FR-11, FR-19, FR-26, U-17, bonus media UI |
| MMI-1 | t-v1-multimodal-inputs.md | ED-62, FR-01, FR-13, FR-14, U-06, bonus media input combinations |
| MED-1 | t-v1-media-chain.md | ED-63, FR-09, FR-13, FR-14, FR-18, U-05, U-06, bonus vision and voice providers |
| MED-2 | t-v1-gemini-transcribe-costs.md | ED-64, FR-09, FR-13, FR-14, FR-23, FR-25, U-05, U-06, Gemini Transcribe 1 fallback and media cost metrics |
| MSG-1 | t-v1-message-types.md | ED-65, FR-04, FR-09, FR-19, FR-23, persisted event message types and photo gate clarification |
| ALN-1 | t-v1-alignment-closeout.md | ED-66, FR-09, advisory photo reply wording alignment and U-19 history owner decision |
| PHG-1 | t-v1-photo-gate-hardening.md | ED-67, FR-09, FR-11, FR-19, hard damage photo gate at intake and staff approval per client data pack |
| DEP-1 | t-v1-deployment-hardening.md | ED-68, FR-01, FR-22, ED-05, ED-61, strict CORS allowlist and production host port 18010 |
| CLN-1 | t-v1-safe-cleanup.md | ED-70, guarded two-week VPS cleanup with exact allowlist and systemd timer |
| RET-1 | t-v1-retro.md | ED-31, PRD Section 16 after delivery row |

Every PRD FR (01 to 26), every U mandate (01 to 20), and every companion deliverable (D1 to D5) maps to at least one ticket. FR-15 policy versioning is owned by t-v1-policy together with FR-14. The full matrix lives in docs/TRACEABILITY_MATRIX.md.
