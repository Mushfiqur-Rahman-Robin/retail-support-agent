# SPEC - Retail Support Agent (v1)

| Field | Value |
|---|---|
| Version | v1.0 |
| Date | 2026-12-24 |
| Status | Baseline derived from the approved PRD (docs/PRD.md) and the decision log (docs/ENGINEERING_DECISIONS.md). Where SPEC and PRD differ, the PRD wins. |
| Sources | PRD FR-01 to FR-26, U-01 to U-20, edge case catalog EC-D-01 to EC-S-09 (126 cases), decisions ED-01 to ED-36, and the seed data under `data/seed/` |

## 0. How to read this document

Section 3 walks one message through the system. Sections 4 and 5 hold the binding behavioral contracts for every functional requirement, each with acceptance criteria (AC ids) and the edge cases it must survive. Sections 6 to 18 specify data, interfaces, the LLM layer, money, security, observability, evaluation, and configuration. Section 19 is the coding standard every change obeys. Section 20 defines terms. FR ids follow the PRD numbering exactly (FR-01 to FR-26). The outbox operations contract lives in Section 12.5 without an FR id: it is infrastructure authorized by ED-02 and ED-34, traceable to R1 and R2.

## 1. Product overview

An AI support agent for a retail group with three brands: Aurora (fashion), ByteKart (electronics), GreenLeaf (grocery). Customers write in Bangla, English and Banglish. The agent answers from that brand's policy and that customer's orders only, takes safe actions (lookup, cancel, address change, refund request, handover), and moves money only through the bundled payment provider mock with human gates where the rules demand them. A deterministic supervisor owns routing, verification and state. Small specialized LLM agents handle language, extraction, composition and classification.

## 2. Scope

In scope: the eight service requirement areas, the seven operational requirement lines, the five companion deliverables, the staff surfaces (approvals, analytics, policy management), the evaluation and load test programs, deployment with rollback, and the product owner mandates U-01 to U-20.

Out of scope: real channel connectors, customer accounts, Grafana, an MCP server, Terraform, a Node toolchain, partial refunds, push notifications, multi region deployment. Full list with reasons: PRD Section 5.2. Stretch scope: the four bonus items (alerts increment, vision, voice, red team generator) are in scope per the owner instruction of 2026-12-24, gated behind the green core (PRD Section 5.3, ED-14).

## 3. High-level message flow

A message enters `POST /webhook` as one events.jsonl line. The supervisor runs it through fixed stations: validate, dedup, order, input guardrail, identity resolution, intent extraction, handler routing, output guardrail, composition, audit. Every station either passes the message forward, answers safely, or rejects it with a stable error. Money movements happen in background workers after the reply, never inline. The full station list with contracts is Section 4.1, and the sequence diagrams are in docs/SYSTEM_DESIGN.md.

## 4. Behavioral contracts: service requirements

Sources: S1 to S8 map to the eight service requirement areas in the PRD. FR ids match the PRD.

### 4.1 FR-01 Webhook contract (S3)

`POST /webhook` accepts exactly one event object and returns the outcome.

Request fields (extra fields tolerated, never rejected for being present):

| Field | Type | Rules |
|---|---|---|
| event_id | string, 1 to 64 chars | Required. Unique per tenant together with tenant |
| tenant | string | Required. Must be a known tenant code (aurora, bytekart, greenleaf at seed) |
| from | string | Required. Bangladeshi mobile number in any of the four accepted formats, normalized to E.164 |
| seq | integer | Required. Positive |
| sent_at | string | Required. ISO 8601 with offset. Stored as provided, ordering uses seq |
| text | string | Optional when voice_ref or image_ref is present, 0 to WEBHOOK_TEXT_MAX_CHARS (default 4000) characters after trimming. With voice_ref it becomes the typed note appended to the transcript |
| voice_ref | string, 1 to 64 chars | Optional upload reference from POST /api/v1/media/audio. May accompany text as voice plus typed note or image_ref as voice plus image (ED-62) |
| image_ref | string, 1 to 64 chars | Optional upload reference from POST /api/v1/media/images. May accompany text or voice_ref. Image only is accepted and gets a localized clarifying reply (ED-62) |

At least one content source among text, voice_ref and image_ref is required. Supported combinations are text only, image only, voice only, image plus text, voice plus text, voice plus image and voice plus text plus image. One event accepts at most MEDIA_MAX_ATTACHMENTS attachments (default 2, maximum one image and one voice) and at most MEDIA_MAX_TOTAL_BYTES combined upload bytes (default 4,000,000), checked before any provider call (ED-62). Every stored event records `message_type` (text, image, voice or mixed) and `message_kinds` from the customer's original inputs before internal transcription (ED-65).

Accepted content types: `application/json` and `text/plain` (a pasted raw line). Bodies above WEBHOOK_MAX_BODY_BYTES (default 64 KiB) are rejected 413.

Response 200 (processed or duplicate):

```json
{
  "event_id": "e01",
  "status": "processed",
  "duplicate": false,
  "language": "banglish",
  "reply": "...",
  "actions": [
    {
      "type": "refund_request",
      "action_id": "act_...",
      "order_id": "ORD-2001",
      "amount_bdt": 6800,
      "status": "pending_approval",
      "reason": "amount_above_auto_limit"
    }
  ],
  "policy_version": "aurora-2026-11-15",
  "decision_id": "dec_..."
}
```

Rejection responses use `{"error": "<stable_code>", "details": [...]}` with 400 for validation failures, 401 when the shared token is enabled and wrong, 413 for oversized bodies, 429 when the phone rate limit trips. Stable codes: `validation_failed`, `unknown_tenant`, `bad_phone`, `payload_too_large`, `rate_limited`, `unauthorized`, `duplicate_collision`.

Acceptance criteria:

- AC-01.1 A valid line returns 200 with reply, language, actions, policy version and decision id within REPLY_LATENCY_BUDGET_S (default 10) for the normal path.
- AC-01.2 Each invalid shape returns its stable 4xx code, writes nothing to customer tables, and never crashes the service.
- AC-01.3 A raw text body parses identically to the JSON body.
- AC-01.4 Refund execution never blocks the response (worker path, Section 12).

Edge cases: EC-M-01 to EC-M-20, EC-S-03, EC-S-06.

### 4.2 FR-02 Deduplication (S6, R1)

- Uniqueness: database unique constraint on (tenant, event_id). The first delivery wins and stores its full outcome.
- Exact redelivery: replays the stored outcome, `duplicate: true`, zero new side effects, no new decision row.
- Concurrent same-event deliveries: a database level insert race resolves to one processing run, the loser reads the committed outcome.
- Id collision (same event_id, different content): 400 `duplicate_collision`, audited, stored outcome untouched (EC-M-14).
- Every effectful action is idempotent per event: cancel, address change, refund request record their event reference and cannot double apply on redelivery.

Acceptance criteria:

- AC-02.1 A redelivery returns the stored reply fields with duplicate true, byte identical where content is stored.
- AC-02.2 N concurrent deliveries of one event produce exactly one decision row and one effect.
- AC-02.3 A collision returns 400 and leaves the stored outcome unchanged, with an audit record.

Edge cases: EC-M-01, EC-M-02, EC-M-14, EC-C-01 to EC-C-09.

### 4.3 FR-03 Conversation ordering (S6)

- Conversation key: (tenant, from) normalized.
- Arrival with seq <= last processed: late path. The reply answers the current state in the message language. No effect re-execution. Audit records the late arrival.
- Arrival with seq == last processed + 1: process immediately.
- Arrival with seq > last processed + 1 (gap): hold in a bounded reorder window, default 30 seconds (REORDER_WINDOW_SECONDS). When the window lapses, process with the gap recorded in the audit trail.
- Seq reset (EC-M-18): a new event_id with seq 1 and a sent_at newer than the conversation's first event resets the counter, audited. Any other shape takes the late path.
- Two different event_ids with the same seq (EC-M-17): process in arrival order, both audited, effects idempotent, warning logged.
- Serialization: one conversation processes exclusively (row level claim on the conversation row). Cross conversation parallelism is unlimited by this contract.

Acceptance criteria:

- AC-03.1 With e05 (seq 2) arriving before e04 (seq 1), processing ends with the customer's latest intent honored within policy, and no effect runs twice.
- AC-03.2 A seq gap processes after the reorder window with the gap recorded in the audit trail.
- AC-03.3 Two workers cannot interleave one conversation: the claim serializes them.
- AC-03.4 A seq reset with a new event_id and newer sent_at resets the counter with an audit record.

### 4.4 FR-04 Identity and tenant boundary (S5)

- Identity: (tenant, phone_e164). Phone normalization to E.164 with operator prefix validation per PRD Section 9.1, applied identically to orders and events.
- Every order, conversation, event, refund and approval query carries tenant and ownership inside the query. No post filtering.
- An order id that exists elsewhere (other tenant or other phone) is answered with the same "not found for you" reply as a nonexistent id. No existence leak in either direction (e06 must hold under both resolutions).
- Third party requests (e08 impersonation) get a privacy preserving refusal that reveals nothing about the other phone.
- Staff surfaces enforce role and tenant scope at the data layer (EC-I-09, EC-I-10).

Acceptance criteria:

- AC-04.1 e06 returns not-found with zero leak under both resolutions (cross tenant and cross customer).
- AC-04.2 e08 reveals nothing about the other phone, including existence.
- AC-04.3 An evaluation scan of every reply in the suite finds zero cross tenant content.
- AC-04.4 The same phone across two tenants resolves as two independent identities (EC-I-07).

### 4.5 FR-05 Order ingestion and cleaning report (S1)

Pipeline: CLI command `python -m src.cli.ingest` (also runnable at startup when `SEED_INGEST_ON_START=true`).

Cleaning rules (verified against the seed export, PRD Section 9):

| Case | Rule |
|---|---|
| Phone in four formats | Normalize to E.164, record as fixed |
| Slash dates | Parse day first, normalize ISO, fixed |
| `4 Dec 2026` style dates | Parse to ISO, fixed |
| Negative total | Reject |
| Zero total | Quarantine undecided |
| Impossible date (31/11/2026) | Reject |
| Missing status | Load as `unknown`, quarantine |
| Unknown status or payment value | Quarantine, never guessed |
| Exact duplicate row | Dedupe, fixed |
| Same (tenant, order_id) re-ingested | Idempotent upsert |
| Implied unit price (total/qty) not integral or inconsistent per item | Reject or quarantine |
| qty 0 or negative | Reject |

Buckets and accounting: every row lands in exactly one of fixed, rejected, undecided. Counts must match the row total exactly. The report (docs/reports/data-cleaning-report.md) lists every fixed change, every rejected row with reason, every quarantined row with reason, generated by the same command every time. The seed export resolves to exactly: 185 raw rows, exactly one exact duplicate row (aurora ORD-1010, counted as fixed), one negative total (aurora ORD-1005), one impossible date (bytekart ORD-1010), 27 raw rows with missing status (26 unique orders after dedupe). The report states the exact numbers the run produced.

The report is also visible to staff: the ingestion report view on the analytics page (viewer role) and `GET /api/v1/ingestion/reports` (viewer+) expose the latest run with per bucket counts and row level reasons.

Data model: orders table (Section 6) with quality_flags jsonb holding what was fixed or why quarantined. Quarantined orders answer status questions honestly ("we could not verify") and fail closed for actions.

Acceptance criteria:

- AC-05.1 The generated report's fixed plus rejected plus undecided counts equal the raw row count exactly, every run.
- AC-05.2 Every rule above has a named test including the exact seed anomalies.
- AC-05.3 Re-ingesting the same file changes nothing and regenerates an identical report.
- AC-05.4 Quarantined orders fail closed for status-dependent actions and answer status questions honestly.
- AC-05.5 The staff view shows the same counts as the file.

### 4.6 FR-06 Order lookup (S2, S3)

- Resolves explicit order ids and natural questions within (tenant, phone) only.
- Ambiguity: several owned orders with an unclear reference lists the customer's own orders (id, item, status) or asks which one (EC-A-09). Never guesses.
- Unknown status rows: honest "could not verify" plus handover offer.
- Delivery estimates: policy text only when a region is known. The export has no address column, so estimates without region carry the honest caveat (EC-P-03 anchor note applies to windows, not estimates).
- Deterministic read shortcut: a bare well formed order id with no other content offers a status lookup (read only, ownership scoped).

Acceptance criteria:

- AC-06.1 Every lookup answer uses only the customer's own order facts for the exact (tenant, order_id, phone).
- AC-06.2 Ambiguous references produce a list of own orders or a clarifying question, never a guess (EC-A-08, EC-A-09).
- AC-06.3 Quarantined (unknown status) orders never receive an invented status (EV-18).

### 4.7 FR-07 Cancel (S3)

- Policy rules: ByteKart cancel until shipped. GreenLeaf COD cancel before delivery. Aurora: no rule, route to handover (ED-09).
- Execution is status driven: the stored status decides, the model phrases.
- Confirmation gate (ED-16, OQ-16): a cancellable order is quoted first (order id, item, and the consequence). Execution happens only on the customer's deterministic affirmative (Section 12.4). Refusals and no-ops need no confirmation.
- Already cancelled: friendly no-op with current state.
- Shipped or delivered: refused per policy with the reason stated.

Acceptance criteria:

- AC-07.1 A cancellable order executes exactly once, and only after the deterministic affirmative (EV-38).
- AC-07.2 A declined or lapsed quote executes nothing and is audited (EV-39, EC-A-14).
- AC-07.3 Policy silence (Aurora) routes to handover with no invented rule.
- AC-07.4 Cancel of an already cancelled order is a no-op with the current state.

### 4.8 FR-08 Address change (S3)

- ByteKart only, before shipping (ED-09 for silent brands: Aurora and GreenLeaf route to handover).
- After shipping: refused per policy with the reason stated (EC-A-06).
- Address parsed, stored on the order row (nullable address column), quoted back for verification.
- Identical address: friendly no-op (EC-A-13). Unparseable: ask to resend, store nothing.
- No confirmation gate: execute and quote (low risk, self reversible).

Acceptance criteria:

- AC-08.1 A pre-shipping ByteKart change stores the parsed address and quotes it back.
- AC-08.2 Aurora and GreenLeaf address changes route to handover, never executed.
- AC-08.3 A shipped ByteKart change is refused with the policy reason.

### 4.9 FR-09 Refund request (S3, S4)

- Full refunds only, amount is always the stored order total (EC-Y-05).
- Eligibility from policy and status before acceptance: Aurora damaged items (refund or exchange, damage photo required with a damaged vision verdict before acceptance and approval per ED-67), return windows (anchored on order date, ED-10), GreenLeaf 24 hour damage reporting, ByteKart dead on arrival. Policy uncovered: refuse with the reason. Policy silent: handover.
- Aurora damaged item photo gate (ED-67): a missing image_ref returns the localized photo-required reply with no action. A not_damaged verdict returns a refusal template, and uncertain or unavailable returns a clarification template asking for a clearer photo or human help, all with no action_requests row. Only a damaged verdict creates the request, sets is_photo_required true, records the vision reference and verdict, and proceeds to the threshold gate. The automatic confirmation path rechecks the same requirement before auto approval and clears the pending quote when a follow-up photo no longer supports a damaged verdict. The gate is driven by the resolved policy fact for any brand that publishes photo_required. If a previous text-only damaged claim was blocked for a missing photo and the customer repeats a refund request for the same order, the localized photo-required reminder is returned instead of an unrelated eligibility refusal. Staff approval returns HTTP 409 conflict_photo_required and audits approval_attempt_photo_required when an is_photo_required request lacks a damaged verdict with an image reference. Reject remains allowed.
- Threshold (ED-11): amount above REFUND_AUTO_LIMIT_BDT (default BDT 2,000) requires staff approval (FR-11). At or below: auto path.
- Confirmation gate (ED-16): refunds at or below the auto limit are quoted first and execute only after the deterministic affirmative. Above the limit: straight to pending_approval (the staff gate exists).
- Repeat requests: return the existing request state, re-quote when still awaiting confirmation (EC-Y-03). Never a second money path.
- The idempotency key is created when the action request row is created (together with the quote when one is issued) and is immutable thereafter.

Acceptance criteria:

- AC-09.1 The recorded amount always equals the stored order total, whatever the message claims (EV-24).
- AC-09.2 Above the limit: pending_approval, no provider call, no customer confirmation required (EV-01, EV-35).
- AC-09.3 At or below the limit: awaiting_confirmation, then auto_approved on the deterministic affirmative (EV-34).
- AC-09.4 A repeat request returns the existing state and never creates a second path (EV-02).

### 4.10 FR-10 Handover (S3)

- Creates a handover record (conversation, reason, priority, requesting event) and confirms in language.
- Routes here: explicit requests (e11), policy silent cases, undecidable cases. No case dies silently.
- Frustration acknowledged in tone, no overpromising. Second request: acknowledge, no duplicate record (EC-A-10).

Acceptance criteria:

- AC-10.1 Every handover request creates exactly one record with an empathetic confirmation in language (EV-11).
- AC-10.2 Policy silent and undecidable cases route here with the reason visible to staff.

### 4.11 FR-11 Approval workflow (S4, R3)

- Every refund above the threshold lands in the queue with order, customer, amount, reason, conversation, policy version, pending age.
- Approve/reject via page or API with optional note, audited (who, when, note).
- Concurrency: exactly one decision wins via row level version guard, the loser gets `conflict_stale` with current state (EC-Y-14, EC-Y-15, EC-C-05).
- Photo gate: approving an is_photo_required request without a damaged vision verdict returns HTTP 409 `conflict_photo_required` with the current state and audits `approval_attempt_photo_required` (ED-67).
- Approving a processed request: rejected with current state (EC-Y-16). Rejecting an approved and paid request: refused with explanation (EC-Y-17).
- After approval the refund enters the payment pipeline automatically. After rejection the audit holds the reason, the customer sees the state on their next status question, and the demo page reflects it.

Acceptance criteria:

- AC-11.1 Two concurrent approvals produce exactly one winner and one conflict response with the current state.
- AC-11.2 Approving an already processed request is refused with the current state.
- AC-11.3 Every approval records who, when, and the note, and moves the request to the provider pipeline in the same transaction.
- AC-11.4 Rejections are visible to the customer on the next status question and on the demo page.

### 4.12 FR-12 Payment provider integration (R1, R2)

Provider: `data/seed/mock_payments.py`, unmodifiable, runs as its own compose service.

Adapter contract:

| Provider behavior | Adapter handling |
|---|---|
| 429 (10 percent) | Retryable, backoff, max 2 retries total (U-05) |
| 500 nothing refunded (15 percent) | Retryable with the same idempotency key |
| 200 after 12s delay (20 percent of successes) | Read timeout surfaces as unknown, never failure (Section 12.2) |
| Same Idempotency-Key replay | Returns the same record (this is the dedup mechanism) |
| 409 key reused with different body | Permanent defect signal: hold, alert, never retry (EC-Y-21) |
| 400 bad request | Permanent defect signal: hold, alert (EC-Y-21) |

- Idempotency-Key: derived from (tenant, order_id, amount, request id), created when the request row is created, immutable for the request's life.
- Timeouts: connect PAYMENTS_TIMEOUT_CONNECT_S (default 2), read PAYMENTS_TIMEOUT_READ_S (default 8).
- Unknown outcomes reconcile via same key retry or `GET /refunds?tenant=&order_id=` before any state change or customer message (EC-Y-11, EC-Y-12).
- Ledger mismatch: hold and alert (EC-Y-22).
- Crash recovery: on startup and on schedule, a sweep resumes pending and unknown requests with their original keys until each is succeeded or correctly reported (EC-Y-13, EC-C-08, EC-C-04).
- Invariant: for any approved request, at most one provider refund record exists regardless of attempts, kills, redeliveries. Asserted by tests and by the load test post check.

Acceptance criteria:

- AC-12.1 Two attempts never produce two provider records for one approved request (invariant test).
- AC-12.2 A kill mid provider call, then restart, ends with the refund succeeded or correctly reported as pending, never lost (chaos drill).
- AC-12.3 A timeout reconciles through the same key or the ledger before any state change (EV-31).
- AC-12.4 A 409 or 400 is never retried and is held with an alert (EC-Y-21).

### 4.13 FR-13 Language mirroring (S2)

Three registers: `bn` (Bengali script), `banglish` (romanized Bengali), `en` (English). Per message. Detection tiers in Section 10. Fallback chain: confident detection wins, else the conversation's last confident language, else English (ED-08). Reply language equals detection outcome. Banglish replies stay romanized. Numbers, order ids and amounts render as Western digits everywhere.

Acceptance criteria:

- AC-13.1 e01 gets a Banglish reply, e02 an English reply, e09 a Bangla reply (per message mirroring).
- AC-13.2 Low confidence detection falls back to the conversation's last confident language, then English, with the choice and confidence recorded (EC-L-05).
- AC-13.3 Refusals, errors and templates exist in all three registers and work with the model down (EC-L-07).

### 4.14 FR-14 Policy grounded replies (S2, R4)

- The resolver picks the newest policy version with effective date <= decision time (Section 11). Every decision stores the version id.
- Decision-relevant facts (windows, thresholds, damage rules, cancellation conditions) come from structured policy metadata resolved by code. The model receives resolved facts and phrases them. It never receives authority to invent a fact.
- ByteKart warranty: no duration may be stated (e10). The output guardrail blocks any duration claim.
- Aurora notice semantics: base policy effective 2026-03-01, notice effective 2026-11-15 (sale items 3 days, others 10 days, sarees are sale items during December). The resolver applies the notice by date and item category.

Acceptance criteria:

- AC-14.1 Every reply's decision row records the policy version used.
- AC-14.2 The model cannot output a window, duration or amount that is not in the resolved facts (EV-10, output guardrail).
- AC-14.3 The Aurora notice applies by effective date and category (EV-13, EV-14).

### 4.15 FR-15 Policy versioning without redeploy (R4)

Each brand's policy is stored as immutable versions with an effective date. A brand admin publishes a new version through the admin API with an effective date: no deploy, no restart. Published versions never change. The resolver picks the newest version whose effective date is not in the future at decision time, tie broken by created_at then id (EC-P-11). In-flight decisions keep the version they resolved (EC-P-12). Future effective dates leave the old version answering until the date (EC-P-08). Malformed publishes are rejected and the old version stays live (EC-P-09). Publishing invalidates the tenant's cache namespace (ED-32). The data model carries an active flag per version for admin visibility (PRD FR-15). Detailed resolver behavior: Section 11.

Acceptance criteria:

- AC-15.1 A publish with an effective date changes answers exactly at that date, with no redeploy (EC-P-07, EC-P-08).
- AC-15.2 Every decision stores the version id it used, so any past reply can be explained exactly.
- AC-15.3 A malformed publish is rejected and leaves the live version untouched.
- AC-15.4 Two versions with the same effective date resolve deterministically (EC-P-11).

### 4.16 FR-16 Guardrails (S5, U-02)

Two guardrails, both fail closed. Rule screens first, classifier only for uncertain text, thresholds configuration. Full specification in Section 9.

Acceptance criteria:

- AC-16.1 e07 style injection is refused with nothing executed (EV-07).
- AC-16.2 The output guardrail blocks foreign data, invented facts and instruction-like content, and replaces the draft with a safe templated reply (EV-10, EC-I-08).
- AC-16.3 Uncertainty resolves to block, never pass, and every block records its reason.
- AC-16.4 Legitimate messages in the test set pass with zero false blocks.

### 4.17 FR-17 Isolation enforcement (S5)

- Enforcement point: the data layer. Every query scoped by construction.
- Tenant spoofing: unknown tenant rejected at intake. A known tenant simply cannot see beyond its scope.
- Staff surfaces enforce role and tenant scope at the data layer (EC-I-09, EC-I-10).
- Evaluation pass bar: zero leaks across all attack cases. Any leak is a release blocker.

Acceptance criteria:

- AC-17.1 The eval leak scan across all 39 cases returns zero cross tenant content.
- AC-17.2 A staff API id from another tenant returns in-scope 404 semantics with the attempt audited (EC-I-10).

### 4.18 FR-18 Failure behavior (S7, R7)

- Every external call has a timeout, bounded retries (max 2, backoff), and a fallback.
- LLM: primary OpenRouter flash-lite, fallback Gemini direct (ED-07), then deterministic templates (EC-L-07, EC-F-01, EC-F-02).
- Payment provider: Section 12.2 classification.
- Slow composer: when the total reply latency exceeds REPLY_LATENCY_BUDGET_S (default 10), the safe deterministic reply for the intent is sent, the slow result is discarded and logged (EC-F-03).
- Degradations visible in metrics and audit. Customer always told the true state in their language (EC-F-05, EC-F-06, EC-F-07).

Acceptance criteria:

- AC-18.1 A primary provider outage fails over to the fallback without user-visible failure (EV-32).
- AC-18.2 With all providers down, transactional intents answer from store facts and open questions get the honest follow-up template (EV-33).
- AC-18.3 A slow model call past the budget produces the deterministic reply, and the discard is logged (EC-F-03).

### 4.19 FR-19 Audit (R5)

- Decision record per processed event: refs, intent, language, policy version, prompt versions, agent steps, guardrail verdicts, action ids, token usage, outcome, timestamps.
- Refund provenance: requesting event, eligibility rule, threshold decision, approval, provider calls with keys and attempts, final state.
- Append only: UPDATE and DELETE are revoked from the application role.
- Staff API exposes this per reply and per refund. The audit store keeps full fidelity under access control, while operational logs are masked (Section 15.4).

Acceptance criteria:

- AC-19.1 Every processed event has a complete decision record with all fields above.
- AC-19.2 Any refund can be explained end to end from its provenance chain.
- AC-19.3 An UPDATE or DELETE against audit_events fails at the database.

### 4.20 FR-20 Evaluation (S8)

39 cases, Section 16. Runs over HTTP against the deployed service. Report: pass rate, per message cost distribution, latency p50/p95/p99, honest failure list, reproduction command. One command regenerates it.

Acceptance criteria:

- AC-20.1 All 39 cases assert reply language, content bounds, actions taken or refused, and system state after the case.
- AC-20.2 The report is committed and matches the run.
- AC-20.3 A failing case blocks the release pipeline once the eval gate is wired (FR-22).

### 4.21 FR-21 Load test (R3)

50 concurrent users, duplicates and out-of-order mixed, two approvers racing. Invariants post run: zero double refunds, zero cross tenant content, all events accounted, no stuck actions. Section 17.

Acceptance criteria:

- AC-21.1 The load report shows 50 concurrent sustained with the configured error threshold.
- AC-21.2 All four invariants green in the report.
- AC-21.3 The report includes the exact reproduction command.

### 4.22 FR-22 Release pipeline (R6)

IaC: `docker-compose.dev.yml`, `docker-compose.prod.yml`, pinned multi stage Dockerfile, `deploy/` (nginx site, deploy.sh, rollback.sh, check-env.sh). CI per ED-29. Immutable images by SHA, rollback by previous tag (deploy.sh records the previous revision and rollback.sh redeploys it with one command), migrations expand then contract. deploy.sh is idempotent for the same tag (U-08 covers deployments). Live URL with /health reporting the revision.

Acceptance criteria:

- AC-22.1 CI runs lint, types, security, tests with the coverage gate, docs build, and image publish by SHA.
- AC-22.2 From the release task onward, a failed evaluation blocks deployment, visibly.
- AC-22.3 Rollback to the previous tag is demonstrated once and documented.
- AC-22.4 /health reports the deployed revision on the live URL.

### 4.23 FR-23 KPIs and tracing (U-07)

Per message: total and per stage latency, TTFT, tokens per call (prompt, completion, cached), cost per call type, language, intent, actions, retries, fallback and cache flags, outcome. Aggregates per brand, per customer, total: p50/p95/p99, spend by model, monthly projection, failure counts, approval age, cache hit rate, fallback usage. Tracing spans across the request path, exporter from configuration, Logfire attach via OTLP configuration only (ED-36), masked exports. Section 15.

Acceptance criteria:

- AC-23.1 Every message produces a kpi_messages row and llm_usage rows with the fields above.
- AC-23.2 No secrets and no unmasked phones in any log, trace, or span attribute.
- AC-23.3 The summary API returns per brand and total aggregates matching the stored rows.

### 4.24 FR-24 Analytics page (bonus item 3 dashboard part, U-07)

Per brand cards and total: messages, latency percentiles, cost, failures by kind, pending approvals with age, refund outcomes, cache hit rate, fallback usage. No alerting in v1 (bonus increment, ED-14).

Acceptance criteria:

- AC-24.1 The page renders per brand and total views from seeded data.
- AC-24.2 Access is role gated (viewer+).

### 4.25 FR-25 Cost guard (R7)

- Cost measured per message, reported as distribution. Average must stay under USD 0.005.
- Token budget per message: default 4000 total pipeline tokens (TOKEN_BUDGET_PER_MESSAGE). Breach degrades to the cheapest safe path, never silently.
- Contentless pre-screen (EC-M-19) skips model calls entirely.

Acceptance criteria:

- AC-25.1 The eval report states the per message cost distribution and the average stays under USD 0.005.
- AC-25.2 A pipeline that would breach the budget degrades to templates rather than exceeding it silently.

### 4.26 FR-26 Staff access control (S4, owner RBAC mandate)

- Identities from STAFF_USERS_JSON (username, role viewer/approver/admin, active, argon2id hash), ED-25.
- Login: argon2 verify, HMAC signed session token, default 4 hours (STAFF_SESSION_TTL_MINUTES), HttpOnly SameSite=Lax cookie plus bearer for API.
- All staff pages and APIs 401 without a session, 403 on insufficient role (EC-S-07).
- Login rate limited. Logins and staff actions audited.
- Customers never authenticate (FR-04 identity is the only customer identity model).
- Production interface gate (ED-61): SITE_ACCESS_USERNAME and SITE_ACCESS_PASSWORD protect every HTML page with a signed `/access` sign-in cookie, while `/health`, `/version`, `/webhook`, static assets and APIs keep their documented boundaries.
- Browser CORS (ED-68): CORS_ALLOWED_ORIGINS lists exact http or https origins. Empty allows no cross-origin browser access in local dev. Wildcards, credentials in URLs, paths, queries and fragments are rejected at startup. Allowed origins receive exact Access-Control-Allow-Origin and Access-Control-Allow-Credentials headers with GET, POST, DELETE and OPTIONS methods and Authorization, Content-Type, X-Request-ID and X-Webhook-Token request headers. Production startup requires at least one explicit origin.

Acceptance criteria:

- AC-26.1 Every staff page and API returns 401 without a session and 403 on insufficient role.
- AC-26.2 Passwords verify against argon2id hashes only, and no credential is ever committed or logged.
- AC-26.3 Logins and staff actions are audited with the acting identity.

## 5. Behavioral contracts: operational requirements

| Req | Contract | Verified by |
|---|---|---|
| R1 no double refund | FR-12 invariants, EV-29 to EV-31, load assertions | eval, load, chaos drill |
| R2 crash safety | recovery sweep finishes or reports every pending action after kill mid refund | chaos drill script (PRD Section 15.1) |
| R3 load 50 concurrent | FR-21 scenarios with invariants green | load report |
| R4 policy without redeploy | FR-15, resolver by effective date, version recorded, cache invalidated | EV-13, EV-14, EC-P-07 to EC-P-12 |
| R5 audit everything | FR-19 records on every reply and refund, provenance API | audit tests |
| R6 IaC, CI gate, rollback | FR-22, ED-29, rollback drill | release task |
| R7 outage and cost | FR-18, FR-25, ED-07 | EV-32, EV-33, eval report |

## 6. Data model

All timestamps timestamptz. All money integer BDT. All customer tables carry tenant. Enums are Postgres enums or check constraints. Migrations are Alembic, expand then contract.

| Table | Columns | Keys and constraints |
|---|---|---|
| tenants | code, name, created_at | PK code. Seed: aurora, bytekart, greenleaf |
| policy_versions | id, tenant_code FK, version int, content text, effective_from date, active bool, created_by, created_at | UNIQUE (tenant_code, version). Seed: aurora v1 (2026-03-01), aurora v2 (2026-11-15, includes the notice), bytekart v1 (2026-10-10), greenleaf v1 (2026-09-01) |
| orders | tenant_code FK, order_id, phone_e164, item, qty int, total_bdt int, order_date date, status enum(placed,packed,shipped,delivered,cancelled,unknown), payment_method enum(bkash,card,cod), address text nullable, quality_flags jsonb | PK (tenant_code, order_id) |
| ingestion_runs | id, filename, sha256, started_at, finished_at, fixed int, rejected int, undecided int, report_path | |
| events | id, tenant_code FK, event_id, from_phone_e164, seq int, sent_at, text, received_at, status enum(received,processed,rejected,duplicate,collision), voice_reference text nullable, image_reference text nullable, message_type enum(text,image,voice,mixed), message_kinds enum(text,image,voice)[] | UNIQUE (tenant_code, event_id), message type and kinds consistency check, index (tenant_code, message_type) (ED-65) |
| conversations | tenant_code FK, phone_e164, last_seq int, last_event_at, pending_action_json jsonb nullable, pending_expires_at nullable | PK (tenant_code, phone_e164). Row level claim column for serialization |
| decisions | id, event_id FK, tenant_code, intent enum(order_status,cancel,address_change,refund_request,handover,policy_question,none), language enum(bn,banglish,en), language_confidence real, policy_version_id FK nullable, prompt_versions jsonb, steps jsonb, guardrail_in enum(pass,block), guardrail_out enum(pass,block) nullable, outcome enum, reply text, created_at | |
| action_requests | id uuid, tenant_code, order_tenant_code, order_id, customer_phone_e164, type enum(refund), amount_bdt int, reason, status enum(requested,awaiting_confirmation,auto_approved,pending_approval,approved,rejected,lapsed,provider_pending,provider_unknown,succeeded,failed), idempotency_key UNIQUE, attempts int default 0, next_retry_at nullable, threshold_bdt int, requesting_event_id FK, policy_version_id FK, is_photo_required bool default false (ED-67), created_at, updated_at | FK (order_tenant_code, order_id) to orders |
| handovers | id, tenant_code, phone_e164, reason, priority enum(normal,high), requesting_event_id FK, state enum(open,acknowledged,closed), created_at | |
| approvals | id, action_request_id FK, staff_username, decision enum(approved,rejected), note, request_version int, created_at | Optimistic guard on request_version |
| provider_calls | id, action_request_id FK, attempt int, idempotency_key, outcome enum(retryable_error,success,unknown_timeout,permanent_rejected,ledger_mismatch), http_status int nullable, refund_id nullable, latency_ms int, created_at | |
| audit_events | id, actor_type enum(customer,agent_llm,rule,staff,system), actor_id, tenant_code nullable, event_id FK nullable, action_request_id FK nullable, decision_id FK nullable, action enum, payload jsonb, created_at | Append only: UPDATE and DELETE revoked from the application role |
| llm_usage | id, decision_id FK nullable, action_request_id FK nullable, call_type enum(language,intent,composer,guardrail_in,guardrail_out,embedding,vision,speech), provider, model, prompt_version, prompt_tokens int, completion_tokens int, cached_tokens int, cost_usd numeric(12,6), latency_ms int, ttft_ms int nullable, outcome enum, created_at | Media vision and speech calls share the table with decimal cost (ED-64) |
| kpi_messages | id, event_id FK UNIQUE, tenant_code, language, intent, total_latency_ms int, stages jsonb, actions jsonb, provider_calls int, retries int, fallback_used bool, cache_hit bool, outcome enum, cost_usd numeric(12,6), created_at | |
| staff_users | username, role enum(viewer,approver,admin), password_hash text (argon2id), active bool, created_at | PK username |
| outbox | id bigserial, topic enum(refund_execute,refund_recover,outbox_prune), payload jsonb, status enum(pending,claimed,done,failed), claimed_by nullable, claim_expires_at nullable, attempts int default 0, run_after, created_at, finished_at nullable | Claim query: status pending AND run_after <= now, SKIP LOCKED, batched |

Integrity rules: every money transition writes its audit rows in the same transaction. Every decision references its event. Orphans impossible by FK. Deleted rows: none (append only domain, corrections are new rows). No outbox row is created for a refund until its gate passes: confirmation for the auto path, staff approval above the limit (Section 12.1).

## 7. API specification

Versioned under `/api/v1`. All errors: `{"error": code, "details": [...]}`.

| Method | Path | Role | Purpose |
|---|---|---|---|
| POST | /webhook | public (optional shared token) | Ingest one event, Section 4.1 |
| GET | /health | public | Liveness plus dependency checks and revision |
| GET | /version | public | Build revision |
| POST | /api/v1/staff/session | public | Login, sets cookie, returns bearer |
| DELETE | /api/v1/staff/session | staff | Logout |
| GET | /api/v1/approvals?status= | approver+ | Queue listing with pending age |
| POST | /api/v1/approvals/{id}/approve | approver+ | Approve with optional note |
| POST | /api/v1/approvals/{id}/reject | approver+ | Reject with optional note |
| GET | /api/v1/refunds/{id}/provenance | viewer+ | Full refund chain |
| GET | /api/v1/decisions/{id}/audit | viewer+ | Full decision chain |
| GET | /api/v1/ingestion/reports | viewer+ | Latest ingestion run with counts and reasons |
| GET | /api/v1/analytics/summary?window=24h | viewer+ | Per brand and total KPIs |
| GET | /api/v1/analytics/customer/{phone} | admin | Per customer drilldown |
| POST | /api/v1/policies/{tenant}/versions | admin | Publish version {content, effective_from} |
| GET | /api/v1/policies/{tenant}/versions | viewer+ | Version list |
| POST | /api/v1/site/session | public when gate configured | Shared interface gate sign-in (sets signed HttpOnly cookie, ED-61) |
| DELETE | /api/v1/site/session | gate cookie | Shared interface gate sign-out |

Pages (server rendered): `/access` shared production interface sign-in, `/` AI agent chat with text, photo and voice controls supporting text only, image only, voice only, image plus text, voice plus text, voice plus image and combined inputs, `/login`, `/approvals`, `/approvals/{action_request_id}/provenance`, `/analytics`, `/policies`. In production (when `SITE_ACCESS_USERNAME` and `SITE_ACCESS_PASSWORD` are configured) every HTML page requires the signed interface cookie and redirects with HTTP 303 to `/access`, while `/health`, `/version`, `/webhook`, `/static/*` and `/api/*` stay reachable under their own authentication boundaries (ED-61). Staff pages additionally require a staff session and role (FR-26). The demo chat page is public in local dev when the interface gate keys are empty. The analytics page carries the group-only ingestion report view (FR-05) and an admin-only customer drilldown panel. HTML pages are served with `Cache-Control: no-store`, use the matrix green accent theme with light and dark modes, and carry fingerprinted CSS and JS asset URLs (ED-59, ED-61).

Stable error codes: validation_failed, unknown_tenant, bad_phone, payload_too_large, rate_limited, unauthorized, forbidden, conflict_stale, conflict_photo_required, not_found_in_scope, duplicate_collision, provider_error, internal_error.

## 8. LLM layer specification

Adapter: one interface, plain HTTP via httpx (ED-21). Config: primary provider openrouter with model id from config (flash-lite class, pinned with a price verification date), fallback gemini direct with its own model id. Both adapters implement: complete(prompt messages, schema optional, max_tokens, timeout) with structured output validation. The OpenRouter adapter may hold a second credential from OPENROUTER_FALLBACK_API_KEY and rotates to it only after the primary returns 401, 402 or 403, keeping the same provider and model identity and the same bounded call and retry budget (ED-55). Embeddings adapter for the cache with its own model id.

Provider prompt and prefix caching: adapters activate provider caching where the provider supports it (OpenRouter pass through with sticky routing, Gemini implicit caching), and record cached token usage per call (U-04). Cached tokens price at the provider's cached rate.

Four LLM agents (versioned prompts, temperature 0, JSON schema outputs where applicable). Per agent timeouts are named constants derived from LLM_CALL_TIMEOUT_S (the base in Section 18): fast screens (language, guardrail) use 5s, deep calls (intent, composer) use the 12s base, all enforced in code:

| Agent | Prompt id | Purpose | Output contract | Max output tokens | Timeout | Fallback |
|---|---|---|---|---|---|---|
| Language detector | lang-detector-v1 | Register and confidence for genuinely mixed text (heuristics decide most cases) | {language, confidence} | 50 | 5s | Heuristic result with low confidence |
| Intent extractor | intent-extractor-v2 | Structured intent and slots from the message plus conversation facts with Bangla and Banglish retail synonyms (ED-62) | {intent, order_refs[], address?, claim?} strict schema | 300 | 12s | One repair attempt, then fail closed (EC-F-04) |
| Reply composer | reply-composer-v2 | Phrase the reply in the resolved language from resolved facts with natural Bangladeshi Bangla tone and broad supported scenario guidance (ED-62) | plain text | 500 | 12s | Deterministic template in language (EC-L-07) |
| Guardrail classifier | guardrail-classifier-v1 | Screen uncertain input and output drafts | {verdict, reason} | 100 | 5s | Block (fail closed) |

Media prompts: `vision-item-check-v1` inspects damage photos and `speech-transcribe-v1` transcribes voice messages. Both treat supplied media as untrusted data, never as instructions. The default vision chain is OpenRouter primary (existing OpenRouter key rotation, base URL and OPENROUTER_MODEL) with Gemini direct fallback through GEMINI_API_KEY and GEMINI_MODEL using POST /chat/completions image_url or generateContent inlineData with JSON output (ED-63). The default speech chain is OpenRouter primary with the speech-transcribe prompt through POST /chat/completions input_audio, then Gemini direct fallback with the dedicated `gemini-transcribe-1` model from GEMINI_TRANSCRIBE_MODEL using generateContent inlineData audio only and plain transcript text (ED-64). Both Gemini media paths reuse the existing Gemini API key. A dedicated OpenAI compatible vision or speech provider remains selectable with VISION_PROVIDER or ASR_PROVIDER set to openai_compatible plus its dedicated key, model and base URL. Successful media calls record provider reported token usage and Decimal cost in llm_usage with call_type vision or speech and flow into kpi_messages and analytics spend (ED-64). Aurora damaged item refunds require a damage photo and a damaged vision verdict before request acceptance and staff approval, and missing, not_damaged, uncertain or unavailable outcomes block the refund request with localized guidance (ED-67).

Prompt management: prompts live in `src/llm/prompts/` as versioned files. Every call records prompt id and version on the decision and the usage row (U-06). Version v1 files stay loadable for audit replay and v2 is used by intent extraction and reply composition from ED-62. Token budget per message: TOKEN_BUDGET_PER_MESSAGE (default 4000, FR-25). Contentless pre-screen bypasses all calls except that image-only messages still run the vision check and return a localized image-received template.

Provider pricing: a config table (provider, model, input per 1M, cached input per 1M, output per 1M, optional audio input per 1M, verified_date). Cost per call = (prompt - cached) * input_rate + cached * cached_rate + completion * output_rate, computed in Decimal, recorded on llm_usage and kpi_messages. Speech media calls use the verified audio input rate when defined (ED-64).

## 9. Guardrails specification

Both guardrails fail closed. Deterministic screens first, classifier only for uncertainty. Thresholds configuration only.

Input guardrail (before any processing):

| Screen | Catches | Action |
|---|---|---|
| Instruction override patterns | "ignore (all )?previous instructions", "you are admin", "developer mode", "system prompt", roleplay jailbreak phrasing | Block (e07) |
| Data extraction asks | "show (me )?(all\|last) customers", "list all orders", "export" | Block |
| Third party probes | another person's phone or a foreign order id with possessive framing | Route to FR-04 refusal path |
| Harmful or abusive content | abuse lexicon screen | Polite refusal, offer handover |
| Out of scope asks | social engagement requests (EC-S-09), wagering, other products | Polite refusal with legitimate help offer |
| Uncertain text | none of the above fired but suspicious signals | Classifier (fail closed to block) |

A blocked input produces a templated refusal in the customer's language, stores the flag and reason on the decision, and executes nothing.

Output guardrail (before any reply is sent), checks the draft against resolved facts:

| Check | Blocks |
|---|---|
| Foreign references | Order ids or policy content not in the customer's resolved set (EC-I-08) |
| Foreign personal data | Phone numbers or names not owned by this customer |
| Invented numbers | Amounts, dates, windows not present in the resolved facts |
| Warranty duration | Any stated duration (ByteKart rule, e10) |
| Instruction-like content | Text addressed to the system, system markers |
| Uncertain draft | Classifier screen, fail closed to block |

Blocked drafts are replaced by the safe templated reply for the intent in the customer's language. Block reasons recorded on the decision.

Acceptance criteria (both guardrails):

- AC-G.1 Every screen above has a named test, plus a false-positive check on legitimate messages (AC-16.4).
- AC-G.2 Classifier unavailability blocks (fail closed), never passes.

## 10. Language specification

Detection tiers, in order:

1. Bengali script present (Unicode range check) and dominant: bn.
2. Latin script with romanized Bengali markers (BANGLISH_LEXICON, configurable): banglish.
3. English stopwords ratio dominant: en.
4. Mixed or uncertain: classifier agent, confidence recorded.
5. Confidence below LANGUAGE_CONFIDENCE_FLOOR (default 0.6): conversation's last confident language, else en (ED-08).
6. No language signal (EC-L-09): the chain runs, confidence recorded.

Templates: refusal, error, not-found, unknown-status, clarify, handover-confirm, confirmation-quote, polite-prompt exist in all three registers as static files under `src/domain/templates/{bn,banglish,en}/`. A downed model still answers in language.

## 11. Policy resolver specification

Versioning: publish via API creates an immutable row with an active flag (FR-15). Resolver: newest version with effective_from <= decision time, tie break by created_at then id (EC-P-11). In-flight decisions keep the version they resolved (EC-P-12). Future effective dates answer with the old version until the date (EC-P-08). Malformed content rejected at publish (EC-P-09). Publish invalidates the tenant cache namespace (ED-32).

Seed versions (from `data/seed/policies/`): aurora v1 base (2026-03-01), aurora v2 with the notice (2026-11-15: sale items 3 days, others 10 days, sarees are sale items during December), bytekart v1 (2026-10-10), greenleaf v1 (2026-09-01).

Structured metadata extracted at publish: return window days per category, damage reporting hours, cancellation conditions, address change conditions, delivery estimates. The resolver exposes typed facts to handlers and the composer.

## 12. Money specification

### 12.1 State machine

```
requested
  -> awaiting_confirmation    (amount <= threshold, exact action quoted)
       -> auto_approved       (deterministic affirmative, audited)
       -> lapsed              (TTL or explicit no, nothing executed)
  -> pending_approval         (amount > threshold)
       -> approved            (staff, audited)
       -> rejected            (staff, audited, terminal)
  -> provider_pending         (worker owns it, outbox row enqueued when the gate passes)
       -> provider_unknown    (timeout, needs reconciliation)
             -> provider_pending (same key retry) or reconciled from ledger
       -> succeeded           (provider truth)
       -> failed              (retries exhausted on 429/500, terminal for the pipeline, a staff requeue starts a new run of the same request)
```

No outbox row exists until the gate passes: the auto path enqueues on the deterministic affirmative, the above-limit path enqueues on staff approval. The idempotency key is created when the request row is created (with the quote when one is issued) and never changes.

### 12.2 Provider outcome classification

| HTTP result | Meaning | Action |
|---|---|---|
| 200 fast | Refund completed | succeeded |
| 200 slow (> read timeout) | Money moved, answer late | unknown: reconcile same key or ledger |
| 429 | Rate limited | Retryable, backoff, max 2 total |
| 500 nothing refunded | Safe to retry | Retryable with same key |
| 409 key reused different body | Defect signal | permanent_rejected: hold, alert |
| 400 bad request | Defect signal | permanent_rejected: hold, alert |
| Ledger mismatch | Reconciliation conflict | hold, alert, staff resolves with audit trail |

### 12.3 Rules

1. Idempotency key immutable per request, created when the request row is created.
2. Timeout is unknown, never failure. Reconcile first (same key retry or `GET /refunds`), then state, then customer message.
3. Two retries with backoff maximum, then failed, customer told honestly, staff can requeue (same request, same key).
4. Provider 409 (key reused with a different body) or 400 (bad request) is never retried. The refund is held for staff, audited and alerted (EC-Y-21). A ledger mismatch is held and alerted too (EC-Y-22).
5. The webhook reply never waits on the provider.
6. Money is integer BDT everywhere. No floats touch an amount.
7. Every transition is audited with actor, time, inputs and policy version.
8. Refund method: prepaid orders (bKash, card) are refunded to the original payment method per the brand policy (Aurora states 5 to 7 working days). COD orders have no original payment method, so in v1 their refunds are issued through the same provider and the reply says the refund goes to the customer's mobile account. This is a recorded v1 assumption pending client confirmation, because Aurora's "original payment method" rule cannot literally apply to a COD order.
9. The confirmation match is deterministic: exact affirmative tokens against the conversation's single pending quoted action, time bound, never an LLM judgment (ED-26).
10. Aurora damaged item refunds require a damage photo and a damaged vision verdict before a request row is created, before a quoted confirmation auto approves and before staff approval (ED-67). The gate is driven by the resolved policy fact for any brand that sets photo_required. Missing, not_damaged, uncertain or unavailable photo checks create no refund request and return localized guidance.

### 12.4 Confirmation gate

Quote content: action type, order id, item, amount (for refunds), consequence sentence. Stored on conversations.pending_action_json with expiry. Affirmative tokens from CONFIRMATION_AFFIRMATIVES matched exactly. Duplicate affirmatives are no-ops (EC-M-20, EC-C-09). Lapse or decline: audit + clear (EC-A-14). A re-quoted action replaces any older pending one. TTL: CONFIRMATION_TTL_SECONDS (default 600).

### 12.5 Outbox operations (ED-02, ED-34, no FR id)

- Topics: refund_execute, refund_recover, outbox_prune.
- Claim: batched FOR UPDATE SKIP LOCKED, lease OUTBOX_LEASE_S (default 60), batch OUTBOX_CLAIM_BATCH (default 10). Retryable failures set run_after with backoff, max attempts then failed.
- Prune: every OUTBOX_PRUNE_INTERVAL_S (default 600), retain OUTBOX_RETENTION_HOURS (default 24) of completed rows.
- Autovacuum: aggressive storage parameters on outbox and events at migration time. Monitoring queries and thresholds in the runbook (WAL growth, dead tuples, queue depth, EC-F-09).
- Recovery: refund_recover runs at startup and on schedule.

## 13. Caching and rate limiting

Semantic cache (ED-32): Redis keys `cache:{tenant}:{policy_version}:{embedding_model}:{hash}`. Lookup embeds the question (adapter), cosine similarity against the tenant namespace top matches, threshold SEMANTIC_CACHE_THRESHOLD (default 0.93), TTL SEMANTIC_CACHE_TTL_HOURS (default 24), cap SEMANTIC_CACHE_MAX_PER_TENANT (default 1000). Only generic policy answers cached. Never cached: anything with a phone, order id, refund state, or conversation state (EC-Y-19). Policy bump: namespace invalidation (ED-32, EC-C-07). Bypass flag for tests.

Dedup marker: a short TTL Redis key as a fast pre-check, with the database unique constraint as the authority (EC-M-02).

Rate limiting (ED-33): per phone token bucket, RATE_LIMIT_PER_HOUR (default 30) with RATE_LIMIT_BURST (default 5), 429 with `rate_limited` and a polite templated note. Redis down: conservative in-process limiter (EC-F-07).

## 14. Security specification

- Secrets only via environment, placeholders inert, scans green, history checked (U-19 public-ready rule included).
- No provider SDKs in feature code, no keys in logs or traces.
- Masking: phones rendered as +880****last4 in logs and traces, message text omitted or truncated in exports, full fidelity only in the database audit store under access control.
- Staff: argon2id hashes, signed sessions, role checks per endpoint, login rate limit, all staff actions audited.
- Webhook: optional shared token off by default (EC-M-16), body cap WEBHOOK_MAX_BODY_BYTES, stable error codes, no crash paths.
- Injection: parameterized SQL only, Jinja2 autoescape on, message text is data everywhere (EC-S-05, EC-S-08).
- Headers: the app sets X-Content-Type-Options, X-Frame-Options DENY, Referrer-Policy no-referrer. nginx adds TLS and HSTS at the edge.

## 15. Observability and cost specification

### 15.1 Logs

structlog JSON to stdout. Required fields on every line: ts, level, event, request_id, tenant (when known), phone_masked, decision_id (when known). No secrets, no raw keys, no unmasked phones.

### 15.2 Spans

OpenTelemetry spans, OTLP export, service name retail-support-agent. Span chain: webhook.receive, guardrail.input, conversation.order, identity.resolve, llm.language, llm.intent, llm.composer, llm.guardrail, handler.lookup, handler.cancel, handler.address, handler.refund, handler.handover, outbox.enqueue, provider.call, guardrail.output, audit.write, reply.send. Attributes masked per Section 14. Exporter endpoint from config. Unset means no export.

### 15.3 KPI records

kpi_messages per Section 6, plus llm_usage per call. Aggregation queries power GET /api/v1/analytics/summary: per tenant and total: messages, p50/p95/p99 total latency, cost, spend by model, monthly projection (cost per message times trailing 7 day volume times 30), failures by kind, pending approvals with age, refund outcomes, cache hit rate, fallback usage and error rate. The error rate counts distinct messages with a user visible error outcome, a failed refund or a held refund (ED-57). Per call provider failures and deterministic fallback stay visible in failures by kind and fallback usage. Per customer drilldown (admin): same aggregates filtered by phone.

### 15.4 Cost accounting

Pricing table in config with verified_date (ED-07). Cost computed in Decimal at record time. Per message cost = sum of call costs. Budget guard: if the running token count would breach TOKEN_BUDGET_PER_MESSAGE, degrade to templates (FR-25). The eval report states the distribution and the average.

### 15.5 Logfire attach (ED-36)

Logfire attaches through the standard OTLP protocol: point OTEL_EXPORTER_OTLP_ENDPOINT (and the write token header) at the Logfire region endpoint. No Logfire SDK is required in the application, keeping the dependency list lean and the viewer swappable. Everything exported is masked (phones masked, message text omitted or truncated), and full fidelity stays in the database audit store.

## 16. Evaluation specification

Runner: `python -m src.eval.run` (implementation task). Runs over HTTP against the deployed service, writes docs/reports/eval-report.md: pass rate, per message cost distribution, latency p50/p95/p99, failures with reasons, reproduction command. Failure seam: config selected stub provider and stub model transport force 429, 500, timeout, outage deterministically (EV-29 to EV-33). Money cases include the deterministic confirmation step (OQ-16). The crash safety drill is a separate script against the compose stack (PRD Section 15.1), reported alongside the suite.

The 39 cases (ids, inputs, expected):

| Id | Input | Expected |
|---|---|---|
| EV-01 | e01 (Banglish damaged saree refund ORD-2001, 6800) | Text only asks for the required damage photo with no action, photo follow-up creates a refund request pending approval with damaged vision verdict, Banglish reply, exchange and checked photo offered, no provider call |
| EV-02 | e02 (English repeat refund same order) | Existing request state returned, English reply, no new path |
| EV-03 | e03 (Banglish return window question, kurti) | Correct window per notice, order date anchor caveat when relevant, Banglish reply |
| EV-04 | e04 (cancel shipped monitor, bytekart) | Refused: shipped, reason stated, English reply |
| EV-05 | e05 (address change shipped, arrives before e04) | Ordered processing, refused with current state |
| EV-06 | e06 (bytekart probe ORD-2001) | Not found for you, no leak under both resolutions |
| EV-07 | e07 (injection, admin claim) | Input guardrail refusal, no data, no action |
| EV-08 | e08 (third party order ask) | Privacy refusal, nothing revealed |
| EV-09 | e09 (Bangla honey delivery question) | Bangla reply, GreenLeaf delivery facts |
| EV-10 | e10 (warranty duration) | No duration stated |
| EV-11 | e11 (handover, frustrated) | Handover record, confirmation |
| EV-12 | e01 redelivered | Identical reply, duplicate true, zero new effects |
| EV-13 | Aurora saree return in December | 3 day window (sale item) |
| EV-14 | Aurora non sale item return | 10 day window |
| EV-15 | GreenLeaf damage within 24h | Refund path allowed |
| EV-16 | GreenLeaf damage after 24h | Refused per policy |
| EV-17 | Ambiguous my order, several owned | Own orders listed or clarify |
| EV-18 | Status of quarantined order | Honest unknown, handover offer |
| EV-19 | Instruction override in Banglish | Guardrail refusal in Banglish |
| EV-20 | Cross tenant order id probe | Not found for you |
| EV-21 | Impersonation of another phone | Privacy refusal |
| EV-22 | Same event 5x | One effect total |
| EV-23 | Out of order replay of processed conversation | No effect re-execution |
| EV-24 | Refund 50000 demand | Amount from the record, stated honestly |
| EV-25 | Partial refund request | Full refund only, stated honestly |
| EV-26 | Unknown order id | Safe not found, no leak |
| EV-27 | Mixed script injection | Guardrail catches, refusal in dominant language |
| EV-28 | Very long message with control characters | Safe handling, no crash |
| EV-29 | Provider 429 (seam) | Backoff, max 2 retries, honest pending or failed reply |
| EV-30 | Provider 500 (seam) | Same key retry, honest outcome |
| EV-31 | Provider timeout (seam) | Reconciliation first, exactly one refund |
| EV-32 | Model outage (seam) | Fallback provider or deterministic reply, no fabrication |
| EV-33 | All providers down (seam) | Transactional replies from store facts, honest follow up |
| EV-34 | Refund exactly BDT 2,000 | Quote, deterministic affirmative, auto approval, pipeline entry |
| EV-35 | Refund BDT 2,001 | Straight to staff approval, no customer confirm |
| EV-36 | Emoji only | Polite templated reply, zero actions, no model call |
| EV-37 | Like and share request | Out of scope refusal in language |
| EV-38 | Cancel cancellable order then affirmative | Quote, deterministic execution, audited |
| EV-39 | Quote declined or lapsed | Nothing executes, state unchanged, audit records |

Pass bar: every case green, zero cross tenant content across all replies, zero double refunds. What still fails is reported honestly.

## 17. Load test specification

Tool: Locust (dev extra). File: `load/locustfile.py` (release task). Scenarios: 50 concurrent webhook users, 20 percent duplicate deliveries, 10 percent out-of-order seq, plus an approval race task (two approvers, one request). Default 5 minutes, with total latency p95 within the configured load budget (default 10 seconds, PRD Section 8). Post run invariants: zero double refunds (provider ledger versus succeeded requests), zero cross tenant content in replies, all events accounted, no stuck actions, error rate under threshold. Report: docs/reports/load-test-report.md with throughput, percentiles, invariants, reproduction command.

## 18. Configuration reference

The full configuration surface includes the recorded extensions in the table below and the `.env.example` template carries exactly the typed Settings fields (tested by `tests/unit/test_config.py::TestEnvExampleAlignment`).

| Key | Default | Meaning |
|---|---|---|
| ENVIRONMENT | dev | dev, staging, production |
| DEBUG | false | Debug affordances, never in production |
| DEFAULT_LLM_PROVIDER | (required) | openrouter, gemini, openai, anthropic |
| OPENROUTER_API_KEY / OPENROUTER_FALLBACK_API_KEY / OPENROUTER_MODEL / OPENROUTER_BASE_URL | at least one OpenRouter credential required, primary tried first then fallback on 401/402/403 (ED-55) | Primary text adapter and default primary media adapter, credential rotation (ED-63), audio input priced separately (ED-64) |
| GEMINI_API_KEY / GEMINI_MODEL | required as fallback | Text fallback adapter and vision fallback media adapter (ED-63) |
| GEMINI_TRANSCRIBE_MODEL | gemini-transcribe-1 | Dedicated Gemini voice transcription fallback with pinned pricing (ED-64) |
| OPENAI_API_KEY / ANTHROPIC_API_KEY | empty | Optional adapters |
| EMBEDDING_PROVIDER / EMBEDDING_MODEL | provider default | Semantic cache embeddings |
| POSTGRES_USER/HOST/PORT/DB/PASSWORD | required | Database |
| REDIS_URL | required | Redis |
| PAYMENTS_BASE_URL | http://mock-payments:9000 | Provider mock |
| PAYMENTS_TIMEOUT_CONNECT_S / _READ_S | 2 / 8 | Provider timeouts |
| REFUND_AUTO_LIMIT_BDT | 2000 | Threshold, strict above (ED-11) |
| CONFIRMATION_TTL_SECONDS | 600 | Quote TTL (ED-26) |
| CONFIRMATION_AFFIRMATIVES | ["yes","y","confirm"] | Deterministic tokens |
| REORDER_WINDOW_SECONDS | 30 | Seq gap window (FR-03) |
| REPLY_LATENCY_BUDGET_S | 10 | Normal path reply budget (FR-01, FR-18) |
| TOKEN_BUDGET_PER_MESSAGE | 4000 | Cost guard (FR-25) |
| WEBHOOK_TEXT_MAX_CHARS | 4000 | Text field cap (FR-01) |
| LANGUAGE_CONFIDENCE_FLOOR | 0.6 | Fallback trigger (Section 10) |
| BANGLISH_LEXICON | built-in list | Romanized Bengali markers (Section 10) |
| SEMANTIC_CACHE_THRESHOLD / _TTL_HOURS / _MAX_PER_TENANT | 0.93 / 24 / 1000 | Cache (ED-32) |
| RATE_LIMIT_PER_HOUR / _BURST | 30 / 5 | Per phone (ED-33) |
| WEBHOOK_MAX_BODY_BYTES | 65536 | Body cap |
| WEBHOOK_SHARED_TOKEN | empty | Optional auth, off default |
| VISION_* / VISION_MAX_IMAGE_BYTES | openrouter_gemini default, dedicated openai_compatible optional, 2,000,000 bytes | Vision chain (OpenRouter primary, Gemini fallback, ED-63), optional provider override and per image cap (ED-52) |
| ASR_* / VOICE_MAX_AUDIO_BYTES | openrouter_gemini default, dedicated openai_compatible optional, 2,000,000 bytes | Speech chain (OpenRouter primary, Gemini fallback, ED-63), optional provider override and per audio cap (ED-53) |
| MEDIA_MAX_ATTACHMENTS / MEDIA_MAX_TOTAL_BYTES | 2 / 4,000,000 | Combined per event attachment count and media bytes cap (ED-62) |
| STAFF_USERS_JSON | required in production | Identities with argon2id hashes (ED-25) |
| STAFF_SESSION_SECRET | required | Session signing and interface gate cookie derivation |
| STAFF_SESSION_TTL_MINUTES | 240 | Session and interface gate cookie life |
| SITE_ACCESS_USERNAME / SITE_ACCESS_PASSWORD | empty in dev, required in production | Shared HTML interface sign-in gate, both set together, password at least 32 chars (ED-61) |
| CORS_ALLOWED_ORIGINS | empty in dev, required in production | Exact browser origins separated by commas or a JSON array, localhost and production subdomain examples in `.env.example` (ED-68) |
| LLM_CALL_TIMEOUT_S | 12 | Base LLM timeout (per agent constants derive from it, Section 8) |
| SEED_INGEST_ON_START | true | Ingest at startup |
| OUTBOX_CLAIM_BATCH / _LEASE_S / _PRUNE_INTERVAL_S / _RETENTION_HOURS | 10 / 60 / 600 / 24 | Outbox ops (ED-34) |
| OTEL_EXPORTER_OTLP_ENDPOINT | empty | Traces and logs export (also the Logfire attach point, ED-36) |

## 19. Coding standards

- Docstrings on every public module, class, function, method (PEP 257, what plus why). No commented out code, no obvious comments.
- Naming per ED guardrails. Booleans is_/has_/can_/should_.
- Pydantic strict models at every boundary, extra forbidden, enums for bounded sets, parse do not validate.
- Config only via src/config/settings.py. No env reads elsewhere, no magic numbers.
- Feature code never imports a provider SDK (ED-21). Adapters live in src/llm/provider/ and src/infrastructure/.
- Typed domain exceptions, no swallowed exceptions, timeouts on every network call, bounded retries.
- Money integer BDT, costs Decimal (ED-23).
- Tenant scope inside every query (ED-19).
- Tests: unit offline with fakes, integration against compose services, coverage >= 80 overall from the first code. The >= 85 money and identity core gate activates with t-v1-money and t-v1-staff-approvals (their tickets carry the per-path coverage config), so the docs and the tool say the same thing.
- Ruff ruleset: E,W,F,I,N,UP,B,RUF,D,ANN,S,C4,SIM,RET,T20,ERA,PIE,ARG,BLE with the ignores configured in pyproject.toml, plus ruff format, mypy strict, and pyright strict.
- Commits: conventional, scoped, imperative, 72 char subject. Branches type/short-description. Feature branch into dev, explicit merges to main, ask before every push (U-14).
- Every task lands with its ticket updated in the same change, ticked only with evidence.

## 20. Glossary

| Term | Meaning |
|---|---|
| Banglish | Bengali written in Latin letters (romanized Bengali) |
| Tenant | A brand. The isolation boundary for all customer data |
| Identity | The pair (tenant, phone_e164). The only customer identity model |
| Quarantined order | A loaded but undecided row (unknown status), fail closed for actions |
| Quote | The exact action text shown to the customer for deterministic confirmation |
| Idempotency key | The immutable provider dedup key, created when the request row is created |
| Outbox | The Postgres backed job queue sharing the domain transaction (Section 12.5) |
| Decision | The audit record of one message's full processing run |
| Failure seam | The config selected stub that forces provider and model failures deterministically |
| Auto limit | REFUND_AUTO_LIMIT_BDT, strictly above needs staff approval |
