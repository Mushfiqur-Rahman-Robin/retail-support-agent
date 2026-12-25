# Scaling to 200 brands and 1 million messages per day

This note describes how the Retail Support Agent grows from the delivered single host deployment to 200 brands and 1 million messages per day. The domain code stays unchanged. Scale is absorbed at the storage, queue and process boundaries that the current ports already isolate.

## Target shape

One million messages per day is about 12 messages per second on average. A retail support day is peaked, so the design target is 100 to 150 messages per second during the busiest two hours, with bursts to 300. Two hundred brands multiply the tenant count, not the per conversation complexity. Every conversation is still keyed by `(tenant, phone)` and every order or refund query still carries its tenant and ownership scope inside the SQL statement.

```mermaid
flowchart LR
    C[Webhook clients] --> E[Edge load balancer and WAF]
    E --> A[Stateless app replicas]
    A --> R[(Redis cluster\nrate limits, dedup markers, cache)]
    A --> P[(Partitioned Postgres\norders, events, decisions, outbox, audit)]
    P --> Q[Partitioned outbox topics]
    Q --> W[Worker pool per topic]
    W --> M[Mock or production payment provider]
    A --> O[OTLP collector and Logfire]
    W --> O
    A --> D[Staff analytics and approvals]
    D --> P
```

The diagram shows the growth path: more stateless app replicas behind the edge, Redis for hot path state, time and tenant aware partitions for the Postgres tables, and worker pools that own the outbox topics. The provider boundary and the repository ports do not change.

## Data isolation

Isolation is a schema guarantee, not an application convention. Every customer bearing table already has a tenant column and every repository query binds `tenant_code` and ownership inside the SQL. At 200 brands the table volume grows, so the scale step is physical partitioning by time range and by tenant hash on `events`, `decisions`, `kpi_messages`, `audit_events` and `outbox`. Tenant keys stay in the primary keys and unique constraints, so cross tenant reads remain impossible even if a future query forgets a filter in review.

Backups and retention become per partition. Staff identities carry a tenant scope, and brand scoped analytics and approval queries remain filtered at the repository boundary. The admin role can see multiple brands only when its identity grants that scope.

## Queues and ordering

The transactional outbox remains the money path authority because the outbox row shares the transaction with the domain state. At 1 million messages per day the outbox grows mostly from refund and notification jobs, not from every webhook. Completed rows are pruned on the 24 hour retention schedule, claims stay batched with `FOR UPDATE SKIP LOCKED`, and the churn tables keep aggressive autovacuum parameters.

When sustained outbox volume reaches the point where one Postgres primary is the bottleneck, the outbox becomes partitioned by time range and topic. A worker pool per topic claims batches independently. If the volume or latency target outgrows Postgres, the same outbox table is drained into partitioned streams, for example Kafka or a managed queue, and the worker adapters switch behind the existing port. The topic contracts (`refund_execute`, `refund_recover`, `outbox_prune`) and the payload fields do not change.

Conversation ordering is serialized per `(tenant, phone)` with a row level claim. Cross conversation parallelism is already unlimited, so the growth path is to partition work by a hash of the conversation key while preserving the claim on the conversation row. Duplicate delivery is still resolved by the `(tenant, event_id)` unique constraint, never by an in memory cache.

## Model choice and monthly cost

The service keeps the flash lite class model pair: OpenRouter as the primary adapter and Gemini direct as fallback, with pricing pinned in configuration and a verified date. The semantic cache answers repeated generic policy questions after the embedding lookup, and the per message token budget fails closed to deterministic templates. At 30 million messages per month the monthly model bill depends linearly on average cost per message:

- At the earlier provider backed evaluation average of USD 0.000009 per message, 30 million messages cost about USD 270 per month. The final local report shows USD 0.000000 because provider quota errors routed replies to deterministic fallback, so the provider backed figure remains the planning estimate.
- At the hard gate of USD 0.005 per message, the same volume would cost USD 150,000 per month, which is why the gate is a release blocker rather than a target.
- A richer model is routed only for ambiguous messages if quality data ever justifies it. The default stays on the low cost pair, with cache hit rate and fallback rate reviewed weekly.

## Monitoring and alerts

Every reply writes a `kpi_messages` row with latency, cost, language, intent, outcome, fallback and cache flags. Traces and masked JSON logs export over OTLP to Logfire or any compatible collector. At scale the alerts that matter are: p95 reply latency above the configured budget, provider failure and fallback rate spikes, cost per brand above the expected band, pending approvals older than the service window, cache hit rate collapse, outbox pending depth above 100 or oldest pending job above 5 minutes, and dead tuple or WAL growth on the churn tables. Brand level dashboards use the same aggregate API, so isolation of operational data follows the same tenant scope as customer data.

## Rollback

Application images are immutable and tagged by commit SHA. Migrations use expand then contract so an application rollback never needs a schema rollback. Policy changes are immutable rows with effective dates and invalidate only the brand cache namespace, so a bad policy is superseded by a new version without a deploy. A failed health check after deploy triggers automatic rollback to the previous image. At 200 brands the same procedure is applied per brand group if routing is sharded.

## Two choices we are least sure about

First, we are least sure whether partitioned Postgres can carry peak outbox traffic without moving to a stream earlier than expected. The current design keeps the transactional outbox as the source of truth, and moving to streams adds operational surface, so the trigger metric (sustained outbox lag and WAL growth at 1 million messages per day) should be measured before committing. Second, we are least sure about the model economics at 30 million messages per month because provider pricing and cache hit rate can move together. The current monthly estimate rests on the measured evaluation average, not a long production baseline, so the cost anomaly alert and per brand caps are the safety net until a quarter of real traffic is available.
