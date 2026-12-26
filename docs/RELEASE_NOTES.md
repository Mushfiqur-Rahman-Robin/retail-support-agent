# Release notes

Version 1.0 is ready for deployment once the owner provides the VPS, DNS and secrets.

Ready next week: the webhook support service for Aurora, ByteKart and GreenLeaf. It answers in Bangla, Banglish and English from each brand policy and the customer's own orders. Customers can check status, change an address where policy allows, cancel with a quoted confirmation, request a full refund at or below BDT 2,000 with confirmation, and ask for a human handover. Refunds above BDT 2,000 wait for staff approval on a role gated page with optimistic concurrency. Refunds use idempotency keys, bounded retries, ledger reconciliation and an outbox worker that finishes approved refunds after a crash.

Also ready: policy publishing with effective dates without redeploy, staff analytics, staff login, the 39 case evaluation suite with zero cross tenant leaks and zero double refunds, the 50 user load test with duplicates, reordering and an approval race, and the chaos drill. Bonus items are ready: damage photo vision checks, Bangla voice messages from the chat UI, analytics alerts and the red team suite. The matrix green UI includes the shared production access gate.

Not ready: WhatsApp, Messenger or Instagram connectors, customer accounts, partial refunds, push notifications, Grafana, an MCP server, Terraform, Kubernetes and multi region deployment. They are deferred because the webhook contract is the integration surface and the staff pages cover operations.
