# Release notes

Version 1.0 of the Retail Support Agent is ready for deployment once the owner provides the VPS, DNS subdomain and repository secrets.

Ready next week: the webhook support service for Aurora, ByteKart and GreenLeaf answering in Bangla, Banglish and English from each brand's policy and the customer's own orders. Customers can check status, change an address where policy allows, cancel with a quoted confirmation, request a full refund through the same confirmation at or below BDT 2,000, and ask for a human handover. Refunds above BDT 2,000 wait for staff approval on a role gated page with optimistic concurrency. Refunds carry idempotency keys, bounded retries, ledger reconciliation on unknown outcomes, and an outbox worker that finishes approved refunds after a crash.

Also ready: policy publishing with effective dates without redeploy, a staff analytics page for latency, cost, failures, cache and fallbacks, staff login with argon2id hashes and signed sessions, the 39 case evaluation suite passing with zero cross tenant leaks and zero double refunds, the 50 user load test with duplicates, out of order arrivals and an approval race, and the crash recovery chaos drill.

Not ready next week: real WhatsApp, Messenger or Instagram connectors, customer accounts, partial refunds, push notifications, Grafana, an external MCP server, Terraform or Kubernetes, and multi region deployment. These are deferred in v1 because the webhook contract is the integration surface, the staff pages cover operations, and a single host keeps the delivery reliable. Bonus items stay gated behind the core.
