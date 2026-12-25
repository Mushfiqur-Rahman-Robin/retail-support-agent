# Code review: the legacy refund module

Review requested on `data/seed/pr/refund.py` with the note "Add refund endpoint. Tested locally, please approve." I would request changes. The comments below are ordered by severity, highest first, and are written as review comments on the pull request.

## Blocker 1: production payment key is hardcoded and printed

`data/seed/pr/refund.py` line 3 defines `PAY_KEY` as a live-looking key in source, and line 23 prints it to stdout with the refund details. A committed key has to be rotated immediately. Printing it writes the secret into every log collector and terminal scrollback. Load the provider credential from secret configuration at runtime, never commit a value, and never log it. The request should carry the key only in the outbound provider request.

## Blocker 2: retries can refund the same order multiple times

The loop around lines 12 to 20 calls the provider again after any non 200 response and swallows every exception with `except Exception: pass`. There is no idempotency key, no timeout on `requests.post`, no response classification, and no reconciliation. The bundled provider is deliberately slow and returns 429 and 500 for a share of calls, so a timeout followed by a retry becomes a second completed refund when the first response arrives late. This is the exact incident mechanism in the worker log. Create the refund request and its immutable idempotency key before the first provider call, persist the request state, classify 429 and 500 as retryable with the same key, classify a timeout as unknown and reconcile through `GET /refunds` before retrying, and never retry 400 or 409. Cap retries and back off.

## Blocker 3: tenant, ownership and eligibility are ignored, and SQL is injectable

Lines 8 and 21 interpolate `order_id` directly into SQL, so the endpoint is open to SQL injection. More importantly, the select and update filter by `order_id` only. Order ids are reusable across brands in this business, so a request for one brand can read or update another brand's order. The selected `status` is never checked, so an order that is already cancelled, not delivered, or already refunded can be refunded again, and `tenant` is passed into the function but never used in any query. Use parameterized SQL, bind tenant and order id in every query, select the row with ownership scope, and enforce status and policy eligibility before accepting the request.

## Blocker 4: the caller controls amount and approval, and money uses float

`amount = float(amount)` on line 9 trusts the caller supplied value, accepts negative or fractional amounts, and uses floating point for money. The stored total is read on line 8 and then ignored. The `approved` argument defaults to `False` but any caller can pass `True`, and there is no authenticated staff identity, role check, decision record, note, or audit row. Amount must come from the stored order record as integer BDT, refunds must be full amount only in v1, and the approval gate must be a server side state transition backed by an authenticated approver with an audit trail. Never expose an approval flag as a caller controlled parameter.

## Major 5: failures are reported as success and the state update is wrong

If all three attempts return 500 or raise, the function still runs `UPDATE orders SET status = 'refunded'` on line 21, commits, and returns `{"status": "ok"}` on line 24. The customer is told the refund succeeded when no money moved, and the order status is left lying about the outcome. The provider payload also does not match the bundled provider contract: it sends `order` and `amount` instead of the `tenant`, `order_id` and `amount_bdt` fields, and it does not validate the response body or the returned refund id. Track a persisted state machine with explicit failure and unknown states, return a truthful error, and validate provider responses strictly at the boundary.

## Major 6: shared SQLite connection is unsafe under concurrent requests

Line 5 shares one `sqlite3.Connection` with `check_same_thread=False` and no lock around the read, provider call and write. Concurrent requests can interleave transactions, corrupt the statement stream, or raise database locked errors. The provider call also sits outside any transaction boundary, so a crash between the provider success and the order update loses the fact that money moved. Use a database technology that supports the intended concurrency, one connection or session per request, and a transactional outbox row written in the same transaction as the refund request state.

## Minor 7: no tests and small correctness debt

The pull request says tested locally but adds no tests. Add unit tests with a fake provider covering duplicate delivery, timeout reconciliation, 429 and 500 bounded retry, 400 and 409 permanent rejection, tenant mismatch, invalid status, negative or fractional amount, and the approval path. Also replace `approved == False` with `not approved`, remove the unused `tenant` value from the query path, and do not print order details or any secret. Requesting changes until the four blockers are addressed.
