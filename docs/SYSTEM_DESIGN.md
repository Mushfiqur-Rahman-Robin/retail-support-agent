# SYSTEM DESIGN - Retail Support Agent (v1)

| Field | Value |
|---|---|
| Version | v1.0 |
| Date | 2026-12-24 |
| Status | Authoritative for entity relationships and interaction sequences. Diagram sources live in docs/assets/ and are embedded here as Mermaid blocks (ED-35). |

## 1. Entity relationship diagram

```mermaid
erDiagram
    tenants ||--o{ policy_versions : publishes
    tenants ||--o{ orders : owns
    tenants ||--o{ events : receives
    tenants ||--o{ conversations : groups
    tenants ||--o{ handovers : opens
    orders ||--o{ action_requests : "money or state effects"
    events ||--o{ decisions : "produces"
    events ||--o{ kpi_messages : "measures"
    conversations ||--o| action_requests : "pending quote"
    action_requests ||--o{ approvals : "gated by"
    action_requests ||--o{ provider_calls : "attempts"
    action_requests ||--o{ audit_events : "audited"
    decisions ||--o{ audit_events : "audited"
    decisions ||--o{ llm_usage : "token records"
    policy_versions ||--o{ decisions : "grounded in"
    staff_users ||--o{ approvals : "acts"
    outbox {
        bigserial id
        enum topic
        jsonb payload
        enum status
        int attempts
        timestamptz run_after
    }
    action_requests {
        uuid id
        enum status
        text idempotency_key
        int amount_bdt
        int threshold_bdt
    }
    orders {
        varchar tenant_code
        varchar order_id
        varchar phone_e164
        enum status
        int total_bdt
    }
```

Integrity rules: PK (tenant_code, order_id) on orders. UNIQUE (tenant_code, event_id) on events. Idempotency keys unique and immutable. audit_events append only (UPDATE and DELETE revoked). Every money transition writes audit rows in the same transaction. Quarantined orders carry status unknown and fail closed for actions.

## 2. Sequence diagrams

### 2.1 Happy path: order status question (EV-09 style)

```mermaid
sequenceDiagram
    participant C as Customer
    participant W as POST /webhook
    participant S as Supervisor
    participant G as Guardrail in
    participant L as LLM agents
    participant H as Handlers
    participant DB as PostgreSQL
    participant O as Guardrail out
    C->>W: event line (bangla, honey delivery)
    W->>DB: insert event (unique arbitrates)
    W->>S: process
    S->>DB: claim conversation, seq check
    S->>G: screens (rule based)
    G-->>S: pass
    S->>L: language detect (heuristic: bn)
    S->>L: intent extract (status)
    S->>H: order_status(own scope)
    H->>DB: scoped query (tenant, phone)
    DB-->>H: order facts
    S->>L: compose reply (facts, bn)
    S->>O: check draft against facts
    O-->>S: pass
    S->>DB: decision + audit + kpi rows
    S-->>C: 200 reply in Bangla
```

### 2.2 Duplicate and out of order delivery (EV-12, EV-05)

```mermaid
sequenceDiagram
    participant CH as Channel
    participant W as POST /webhook
    participant DB as PostgreSQL
    participant S as Supervisor
    CH->>W: e01 (first delivery)
    W->>DB: insert event, process fully, store outcome
    CH->>W: e05 (seq 2, arrives before e04)
    W->>DB: insert event
    S->>DB: conversation last_seq 0, gap detected (e05 is seq 2)
    S->>S: hold in reorder window (30s)
    CH->>W: e04 (seq 1)
    S->>S: window satisfied, process e04 then e05 in order
    CH->>W: e01 again (redelivery)
    W->>DB: unique conflict, load stored outcome
    W-->>CH: same reply, duplicate true, zero effects
```

### 2.3 Confirmation gate: refund up to the auto limit (OQ-16, EV-34, EV-38)

```mermaid
sequenceDiagram
    participant C as Customer
    participant S as Supervisor
    participant DB as PostgreSQL
    participant O as Outbox
    participant P as Worker
    participant M as mock_payments
    C->>S: refund request (own order, BDT 1,600)
    S->>DB: verify ownership, eligibility, amount from record
    S->>DB: action_request(requested, key created), save quote on conversation
    S-->>C: quote reply (order, item, amount, consequence)
    Note over S,DB: request sits in awaiting_confirmation with the quote
    C->>S: "yes" (deterministic affirmative)
    S->>DB: match pending quote, auto_approved, audit
    S->>O: enqueue refund_execute (same transaction)
    P->>M: POST /refund with Idempotency-Key
    M-->>P: 200 refund record
    P->>DB: succeeded, provider_calls row, audit
```

### 2.4 Provider failure and reconciliation (EV-29 to EV-31)

```mermaid
sequenceDiagram
    participant P as Worker
    participant M as mock_payments
    participant DB as PostgreSQL
    P->>M: POST /refund (key K, attempt 1)
    M--xP: 429 or 500 or read timeout
    alt 429 or 500 (retryable, attempts < 2)
        P->>M: POST /refund (same key K, attempt 2)
        M-->>P: 200 record
        P->>DB: succeeded
    else read timeout (unknown)
        P->>DB: provider_unknown, run_after backoff
        P->>M: same key retry or GET /refunds reconcile
        M-->>P: same record (idempotent) or ledger truth
        P->>DB: succeeded (never a second refund)
    else 409 or 400 (defect)
        P->>DB: permanent_rejected, hold, alert
    else ledger mismatch on reconciliation
        P->>DB: hold and alert, staff resolves with the audit trail
    end
```

### 2.5 Crash recovery (R2, EV chaos)

```mermaid
sequenceDiagram
    participant Ops as Operator (or CI)
    participant App as App container
    participant DB as PostgreSQL
    participant M as mock_payments
    Ops->>App: kill -9 mid provider call
    App->>DB: refund stuck provider_pending
    Ops->>App: restart
    App->>DB: startup recovery sweep (claim pending and unknown)
    App->>M: POST /refund with original key
    M-->>App: 200 same record (idempotent replay)
    App->>DB: succeeded, audited
    Note over App,M: every pending action finishes or reports correctly
```

### 2.6 Staff approval above the auto limit (FR-11, EV-01, EV-35)

```mermaid
sequenceDiagram
    participant C as Customer
    participant S as Supervisor
    participant DB as PostgreSQL
    participant A as Approver
    participant P as Worker
    C->>S: refund request (saree order, BDT 6,800)
    S->>DB: action_request(pending_approval, no customer confirm needed)
    S-->>C: Banglish reply: requested, pending approval
    A->>DB: POST /api/v1/approvals/{id}/approve (version guard)
    DB->>P: outbox refund_execute (same transaction)
    P->>P: provider call with idempotency key
```

### 2.7 Policy version change (R4)

```mermaid
sequenceDiagram
    participant Ad as Admin
    participant API as POST /api/v1/policies
    participant DB as PostgreSQL
    participant R as Resolver
    participant RC as Redis cache
    Ad->>API: publish v3 effective 2027-01-01
    API->>DB: insert immutable version, audit
    API->>RC: invalidate tenant namespace
    Note over R: decisions before 2027-01-01 resolve v2, after resolve v3, version recorded per decision
```

## 3. Diagram to requirement traceability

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
