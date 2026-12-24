# SYSTEM DESIGN - Retail Support Agent (v1)

| Field | Value |
|---|---|
| Version | v1.0 |
| Date | 2026-12-24 |
| Status | Authoritative for entity relationships and interaction sequences. Mermaid sources (.mmd) and rendered figures (.png) live in docs/assets/. The figures are the embedded form (ED-35). |

## 1. Entity relationship diagram

![Entity relationships: tenant scoping on every customer table, immutable idempotency keys, append only audit](assets/er.png)

*Figure 1. Entity relationships: tenant scoping on every customer table, immutable idempotency keys, append only audit.*

Integrity rules: PK (tenant_code, order_id) on orders. UNIQUE (tenant_code, event_id) on events. Idempotency keys unique and immutable. audit_events append only (UPDATE and DELETE revoked). Every money transition writes audit rows in the same transaction. Quarantined orders carry status unknown and fail closed for actions.

## 2. Sequence diagrams

### 2.1 Happy path: order status question (EV-09 style)

![Happy path: one Bangla status question through every supervisor station](assets/seq-status-happy-path.png)

*Figure 2.1. Happy path: one Bangla status question through every supervisor station.*

### 2.2 Duplicate and out of order delivery (EV-12, EV-05)

![Duplicate redelivery replays the stored outcome with zero effects, and the seq gap holds in the reorder window](assets/seq-duplicate-out-of-order.png)

*Figure 2.2. Duplicate redelivery replays the stored outcome with zero effects, and the seq gap holds in the reorder window.*

### 2.3 Confirmation gate: refund up to the auto limit (OQ-16, EV-34, EV-38)

![The confirmation gate: the request sits in awaiting_confirmation until the deterministic affirmative, then the outbox row is created](assets/seq-confirmation-gate.png)

*Figure 2.3. The confirmation gate: the request sits in awaiting_confirmation until the deterministic affirmative, then the outbox row is created.*

### 2.4 Provider failure and reconciliation (EV-29 to EV-31)

![Provider outcome classification: retryable 429 and 500, timeout as unknown with same-key reconciliation, defect signals held and alerted, ledger mismatch held](assets/seq-provider-failure.png)

*Figure 2.4. Provider outcome classification: retryable 429 and 500, timeout as unknown with same-key reconciliation, defect signals held and alerted, ledger mismatch held.*

### 2.5 Crash recovery (R2, chaos drill)

![Crash recovery: a kill mid provider call is finished or reported correctly by the startup sweep through the original idempotency key](assets/seq-crash-recovery.png)

*Figure 2.5. Crash recovery: a kill mid provider call is finished or reported correctly by the startup sweep through the original idempotency key.*

### 2.6 Staff approval above the auto limit (FR-11, EV-01, EV-35)

![Staff approval above the auto limit: no customer confirmation, the version guard decides, the outbox row is created in the approval transaction](assets/seq-staff-approval.png)

*Figure 2.6. Staff approval above the auto limit: no customer confirmation, the version guard decides, the outbox row is created in the approval transaction.*

### 2.7 Policy version change (R4)

![Policy versioning: immutable publish with an effective date, instant cache invalidation, per decision version recording](assets/seq-policy-change.png)

*Figure 2.7. Policy versioning: immutable publish with an effective date, instant cache invalidation, per decision version recording.*

## 3. Diagram to requirement traceability

The figures above are generated from the Mermaid sources by `./scripts/render-diagrams.sh` (2x scale, white background). Re-run it after editing any .mmd source, and commit both files together.

| Diagram | Covers |
|---|---|
| ER | Section 6 contracts, FR-04 scoping, FR-18 append only audit |
| 2.1 | FR-01, FR-06, FR-13, FR-14, FR-19, FR-23 happy path |
| 2.2 | FR-02, FR-03 (EV-05, EV-12, EV-22, EV-23) |
| 2.3 | FR-09, FR-12, ED-16 confirmation gate (EV-34, EV-38) |
| 2.4 | FR-12 classification (EV-29 to EV-31, EC-Y-21, EC-Y-22) |
| 2.5 | R2 crash safety (chaos drill, PRD Section 15.1) |
| 2.6 | FR-11 approval (EV-01, EV-35) |
| 2.7 | R4 policy versioning (EC-P-07 to EC-P-12) |

## 4. Design decisions resolved during review

Recorded in docs/ENGINEERING_DECISIONS.md (ED-01 to ED-36). None remain open.
