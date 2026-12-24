"""Initial schema: all SPEC Section 6 tables, enums, constraints, seeds (DATA-1).

Revision ID: 0001
Revises:
Create Date: 2026-12-24

Scope of this migration, traceable to SPEC Section 6 and the t-v1-data-layer
ticket:

- Sixteen tables: tenants, policy_versions, staff_users, orders, ingestion_runs,
  events, conversations, decisions, action_requests, handovers, approvals,
  provider_calls, audit_events, llm_usage, kpi_messages, outbox.
- Postgres enums for every bounded set. Two value sets were unspecified by the
  SPEC column lists and are fixed here as recorded in ED-38:
  decision_outcome (answered, clarified, refused, blocked, handover, quoted,
  late_replay, error) and llm_outcome (succeeded, failed, timeout,
  invalid_output).
- Tenant scoping and ownership live inside the primary keys and foreign keys,
  with ON DELETE RESTRICT everywhere: domain rows never cascade away silently.
- Integrity defense in depth on orders (qty above zero, non negative total),
  events (seq above zero), conversations (pending quote and TTL stored
  together), the idempotency key uniqueness of action_requests, and the
  approvals optimistic concurrency guard (UNIQUE action_request_id and
  request_version: the second same version insert fails at the database,
  SPEC Section 6).
- audit_events is append only two ways: UPDATE and DELETE are revoked from
  PUBLIC, and an unconditional trigger raises on any UPDATE or DELETE, which
  also holds when the application role owns the table (FR-19).
- The outbox and events tables carry aggressive autovacuum storage parameters
  (ED-34), and the ticket's five query paths are indexed.
- Seed data: the three tenants and the four policy versions with their
  internal effective dates (SPEC 11). Aurora v1 carries the base policy as of
  2026-03-01; aurora v2 carries the full policy text including the notice of
  2026-11-15. ByteKart and GreenLeaf carry their full texts verbatim.

Migration policy for future revisions (expand then contract): every schema
change lands in two phases across releases. The expand phase adds tables,
columns and indexes without touching existing reads or writes. The contract
phase, in a later release, drops the old shape after the application reads
the new one exclusively. Nothing is renamed in a single step.
"""

from collections.abc import Sequence
from datetime import date

from alembic import op
from sqlalchemy import text as sql_text

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    _create_enums()
    _create_core_tables()
    _create_customer_tables()
    _create_action_tables()
    _create_bookkeeping_tables()
    _seed_baseline_rows()


def downgrade() -> None:
    _drop_bookkeeping_tables()
    _drop_action_tables()
    _drop_customer_tables()
    _drop_core_tables()
    _drop_enums()


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------

ENUM_DDL: tuple[str, ...] = (
    "CREATE TYPE order_status AS ENUM "
    "('placed', 'packed', 'shipped', 'delivered', 'cancelled', 'unknown')",
    "CREATE TYPE payment_method AS ENUM ('bkash', 'card', 'cod')",
    "CREATE TYPE event_status AS ENUM "
    "('received', 'processed', 'rejected', 'duplicate', 'collision')",
    "CREATE TYPE decision_intent AS ENUM "
    "('order_status', 'cancel', 'address_change', 'refund_request', "
    "'handover', 'policy_question', 'none')",
    "CREATE TYPE reply_language AS ENUM ('bn', 'banglish', 'en')",
    "CREATE TYPE guardrail_verdict AS ENUM ('pass', 'block')",
    "CREATE TYPE decision_outcome AS ENUM "
    "('answered', 'clarified', 'refused', 'blocked', 'handover', 'quoted', "
    "'late_replay', 'error')",
    "CREATE TYPE action_request_type AS ENUM ('refund')",
    "CREATE TYPE action_status AS ENUM "
    "('requested', 'awaiting_confirmation', 'auto_approved', "
    "'pending_approval', 'approved', 'rejected', 'lapsed', "
    "'provider_pending', 'provider_unknown', 'succeeded', 'failed')",
    "CREATE TYPE provider_outcome AS ENUM "
    "('retryable_error', 'success', 'unknown_timeout', "
    "'permanent_rejected', 'ledger_mismatch')",
    "CREATE TYPE staff_role AS ENUM ('viewer', 'approver', 'admin')",
    "CREATE TYPE outbox_topic AS ENUM "
    "('refund_execute', 'refund_recover', 'outbox_prune')",
    "CREATE TYPE outbox_status AS ENUM ('pending', 'claimed', 'done', 'failed')",
    "CREATE TYPE audit_actor_type AS ENUM "
    "('customer', 'agent_llm', 'rule', 'staff', 'system')",
    "CREATE TYPE llm_call_type AS ENUM "
    "('language', 'intent', 'composer', 'guardrail_in', 'guardrail_out', "
    "'embedding')",
    "CREATE TYPE llm_outcome AS ENUM "
    "('succeeded', 'failed', 'timeout', 'invalid_output')",
    "CREATE TYPE handover_priority AS ENUM ('normal', 'high')",
    "CREATE TYPE handover_state AS ENUM ('open', 'acknowledged', 'closed')",
    "CREATE TYPE approval_decision AS ENUM ('approved', 'rejected')",
)

ENUM_DROP_ORDER: tuple[str, ...] = (
    "approval_decision",
    "handover_state",
    "handover_priority",
    "llm_outcome",
    "llm_call_type",
    "audit_actor_type",
    "outbox_status",
    "outbox_topic",
    "staff_role",
    "provider_outcome",
    "action_status",
    "action_request_type",
    "decision_outcome",
    "guardrail_verdict",
    "reply_language",
    "decision_intent",
    "event_status",
    "payment_method",
    "order_status",
)

# Aggressive autovacuum for the two high churn tables (ED-34): the outbox is
# claimed, finished and pruned continuously and events receive every message.
# The reloptions are inlined in the two CREATE TABLE statements above so no
# migration SQL is ever built dynamically.


def _create_enums() -> None:
    for statement in ENUM_DDL:
        op.execute(statement)


def _drop_enums() -> None:
    for enum_name in ENUM_DROP_ORDER:
        op.execute(f"DROP TYPE {enum_name}")


# ---------------------------------------------------------------------------
# Core tables: tenants, policies, staff, the ingest side
# ---------------------------------------------------------------------------


def _create_core_tables() -> None:
    op.execute(
        """
        CREATE TABLE tenants (
            code text PRIMARY KEY,
            name text NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now()
        )
        """
    )
    op.execute(
        """
        CREATE TABLE policy_versions (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            tenant_code text NOT NULL
                REFERENCES tenants(code) ON DELETE RESTRICT,
            version integer NOT NULL,
            content text NOT NULL,
            effective_from date NOT NULL,
            active boolean NOT NULL DEFAULT true,
            created_by text NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT uq_policy_versions_tenant_version
                UNIQUE (tenant_code, version)
        )
        """
    )
    op.execute(
        "CREATE INDEX ix_policy_versions_tenant_code ON policy_versions (tenant_code)"
    )
    op.execute(
        """
        CREATE TABLE staff_users (
            username text PRIMARY KEY,
            role staff_role NOT NULL,
            password_hash text NOT NULL,
            active boolean NOT NULL DEFAULT true,
            created_at timestamptz NOT NULL DEFAULT now()
        )
        """
    )
    op.execute(
        """
        CREATE TABLE orders (
            tenant_code text NOT NULL
                REFERENCES tenants(code) ON DELETE RESTRICT,
            order_id text NOT NULL,
            phone_e164 text NOT NULL,
            item text NOT NULL,
            qty integer NOT NULL CHECK (qty > 0),
            total_bdt integer NOT NULL CHECK (total_bdt >= 0),
            order_date date NOT NULL,
            status order_status NOT NULL,
            payment_method payment_method NOT NULL,
            address text,
            quality_flags jsonb NOT NULL DEFAULT '{}'::jsonb,
            CONSTRAINT pk_orders PRIMARY KEY (tenant_code, order_id)
        )
        """
    )
    op.execute(
        "CREATE INDEX ix_orders_tenant_phone ON orders (tenant_code, phone_e164)"
    )
    op.execute(
        """
        CREATE TABLE ingestion_runs (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            filename text NOT NULL,
            sha256 text NOT NULL,
            started_at timestamptz NOT NULL,
            finished_at timestamptz,
            fixed integer NOT NULL DEFAULT 0,
            rejected integer NOT NULL DEFAULT 0,
            undecided integer NOT NULL DEFAULT 0,
            report_path text NOT NULL
        )
        """
    )


# ---------------------------------------------------------------------------
# Message intake tables: events, conversations, decisions
# ---------------------------------------------------------------------------


def _create_customer_tables() -> None:
    op.execute(
        """
        CREATE TABLE events (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            tenant_code text NOT NULL
                REFERENCES tenants(code) ON DELETE RESTRICT,
            event_id text NOT NULL,
            from_phone_e164 text NOT NULL,
            seq integer NOT NULL CHECK (seq > 0),
            sent_at timestamptz NOT NULL,
            text text NOT NULL,
            received_at timestamptz NOT NULL DEFAULT now(),
            status event_status NOT NULL DEFAULT 'received',
            CONSTRAINT uq_events_tenant_event UNIQUE (tenant_code, event_id)
        ) WITH (
            autovacuum_vacuum_scale_factor = 0.02,
            autovacuum_vacuum_threshold = 100,
            autovacuum_analyze_scale_factor = 0.02,
            autovacuum_analyze_threshold = 100
        )
        """
    )
    op.execute(
        "CREATE INDEX ix_events_tenant_phone_seq "
        "ON events (tenant_code, from_phone_e164, seq)"
    )
    op.execute(
        """
        CREATE TABLE conversations (
            tenant_code text NOT NULL
                REFERENCES tenants(code) ON DELETE RESTRICT,
            phone_e164 text NOT NULL,
            last_seq integer NOT NULL DEFAULT 0,
            last_event_at timestamptz NOT NULL DEFAULT now(),
            pending_action_json jsonb,
            pending_expires_at timestamptz,
            claim_token uuid,
            claim_expires_at timestamptz,
            CONSTRAINT pk_conversations PRIMARY KEY (tenant_code, phone_e164),
            CONSTRAINT conversations_pending_pair_check CHECK (
                (pending_action_json IS NULL) = (pending_expires_at IS NULL)
            )
        )
        """
    )
    op.execute(
        """
        CREATE TABLE decisions (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            event_id bigint NOT NULL
                REFERENCES events(id) ON DELETE RESTRICT,
            tenant_code text NOT NULL
                REFERENCES tenants(code) ON DELETE RESTRICT,
            intent decision_intent NOT NULL,
            language reply_language NOT NULL,
            language_confidence real NOT NULL
                CHECK (language_confidence >= 0 AND language_confidence <= 1),
            policy_version_id bigint
                REFERENCES policy_versions(id) ON DELETE RESTRICT,
            prompt_versions jsonb NOT NULL DEFAULT '{}'::jsonb,
            steps jsonb NOT NULL DEFAULT '[]'::jsonb,
            guardrail_in guardrail_verdict NOT NULL,
            guardrail_out guardrail_verdict,
            outcome decision_outcome NOT NULL,
            reply text NOT NULL DEFAULT '',
            created_at timestamptz NOT NULL DEFAULT now()
        )
        """
    )
    op.execute("CREATE INDEX ix_decisions_event_id ON decisions (event_id)")


# ---------------------------------------------------------------------------
# Action and money tables: requests, handovers, approvals, provider calls
# ---------------------------------------------------------------------------


def _create_action_tables() -> None:
    op.execute(
        """
        CREATE TABLE action_requests (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            tenant_code text NOT NULL
                REFERENCES tenants(code) ON DELETE RESTRICT,
            order_tenant_code text NOT NULL,
            order_id text NOT NULL,
            customer_phone_e164 text NOT NULL,
            type action_request_type NOT NULL,
            amount_bdt integer NOT NULL CHECK (amount_bdt >= 0),
            reason text NOT NULL,
            status action_status NOT NULL,
            idempotency_key text NOT NULL UNIQUE,
            attempts integer NOT NULL DEFAULT 0 CHECK (attempts >= 0),
            next_retry_at timestamptz,
            threshold_bdt integer NOT NULL,
            requesting_event_id bigint NOT NULL
                REFERENCES events(id) ON DELETE RESTRICT,
            policy_version_id bigint NOT NULL
                REFERENCES policy_versions(id) ON DELETE RESTRICT,
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT fk_action_requests_order FOREIGN KEY
                (order_tenant_code, order_id)
                REFERENCES orders (tenant_code, order_id) ON DELETE RESTRICT
        )
        """
    )
    op.execute(
        "CREATE INDEX ix_action_requests_status_retry "
        "ON action_requests (status, next_retry_at)"
    )
    op.execute(
        "CREATE INDEX ix_action_requests_requesting_event "
        "ON action_requests (requesting_event_id)"
    )
    op.execute(
        """
        CREATE TABLE handovers (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            tenant_code text NOT NULL
                REFERENCES tenants(code) ON DELETE RESTRICT,
            phone_e164 text NOT NULL,
            reason text NOT NULL,
            priority handover_priority NOT NULL DEFAULT 'normal',
            requesting_event_id bigint NOT NULL
                REFERENCES events(id) ON DELETE RESTRICT,
            state handover_state NOT NULL DEFAULT 'open',
            created_at timestamptz NOT NULL DEFAULT now()
        )
        """
    )
    op.execute(
        "CREATE INDEX ix_handovers_requesting_event ON handovers (requesting_event_id)"
    )
    op.execute(
        """
        CREATE TABLE approvals (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            action_request_id uuid NOT NULL
                REFERENCES action_requests(id) ON DELETE RESTRICT,
            staff_username text NOT NULL
                REFERENCES staff_users(username) ON DELETE RESTRICT,
            decision approval_decision NOT NULL,
            note text NOT NULL DEFAULT '',
            request_version integer NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT uq_approvals_request_version
                UNIQUE (action_request_id, request_version)
        )
        """
    )
    op.execute(
        "CREATE INDEX ix_approvals_action_request ON approvals (action_request_id)"
    )
    op.execute(
        """
        CREATE TABLE provider_calls (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            action_request_id uuid NOT NULL
                REFERENCES action_requests(id) ON DELETE RESTRICT,
            attempt integer NOT NULL CHECK (attempt >= 1),
            idempotency_key text NOT NULL,
            outcome provider_outcome NOT NULL,
            http_status integer,
            refund_id text,
            latency_ms integer,
            created_at timestamptz NOT NULL DEFAULT now()
        )
        """
    )
    op.execute(
        "CREATE INDEX ix_provider_calls_action_request "
        "ON provider_calls (action_request_id)"
    )


# ---------------------------------------------------------------------------
# Bookkeeping tables: audit (append only), usage, KPI, outbox
# ---------------------------------------------------------------------------


def _create_bookkeeping_tables() -> None:
    op.execute(
        """
        CREATE TABLE audit_events (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            actor_type audit_actor_type NOT NULL,
            actor_id text NOT NULL,
            tenant_code text REFERENCES tenants(code) ON DELETE RESTRICT,
            event_id bigint REFERENCES events(id) ON DELETE RESTRICT,
            action_request_id uuid
                REFERENCES action_requests(id) ON DELETE RESTRICT,
            decision_id bigint REFERENCES decisions(id) ON DELETE RESTRICT,
            action text NOT NULL,
            payload jsonb NOT NULL DEFAULT '{}'::jsonb,
            created_at timestamptz NOT NULL DEFAULT now()
        )
        """
    )
    op.execute("CREATE INDEX ix_audit_events_event_id ON audit_events (event_id)")
    op.execute(
        "CREATE INDEX ix_audit_events_action_request_id "
        "ON audit_events (action_request_id)"
    )
    op.execute("CREATE INDEX ix_audit_events_decision_id ON audit_events (decision_id)")
    op.execute(
        "CREATE INDEX ix_audit_events_tenant_created "
        "ON audit_events (tenant_code, created_at)"
    )
    # Append only enforcement, two independent layers (FR-19). The REVOKE
    # covers a deployment where the application role does not own the table;
    # the trigger holds unconditionally, including when the application role
    # owns the table (the compose and CI reality) because owners bypass
    # privilege checks.
    op.execute("REVOKE UPDATE, DELETE ON audit_events FROM PUBLIC")
    op.execute(
        """
        CREATE FUNCTION enforce_audit_events_append_only() RETURNS trigger
        LANGUAGE plpgsql AS $audit_guard$
        BEGIN
            RAISE EXCEPTION
                'audit_events is append only: % is not permitted (FR-19)',
                TG_OP;
        END;
        $audit_guard$
        """
    )
    op.execute(
        """
        CREATE TRIGGER audit_events_append_only
        BEFORE UPDATE OR DELETE ON audit_events
        FOR EACH ROW EXECUTE FUNCTION enforce_audit_events_append_only()
        """
    )
    op.execute(
        """
        CREATE TABLE llm_usage (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            decision_id bigint
                REFERENCES decisions(id) ON DELETE RESTRICT,
            action_request_id uuid
                REFERENCES action_requests(id) ON DELETE RESTRICT,
            call_type llm_call_type NOT NULL,
            provider text NOT NULL,
            model text NOT NULL,
            prompt_version text NOT NULL,
            prompt_tokens integer NOT NULL CHECK (prompt_tokens >= 0),
            completion_tokens integer NOT NULL
                CHECK (completion_tokens >= 0),
            cached_tokens integer NOT NULL CHECK (cached_tokens >= 0),
            cost_usd numeric(12, 6) NOT NULL,
            latency_ms integer NOT NULL,
            ttft_ms integer,
            outcome llm_outcome NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now()
        )
        """
    )
    op.execute("CREATE INDEX ix_llm_usage_created_at ON llm_usage (created_at)")
    op.execute("CREATE INDEX ix_llm_usage_decision_id ON llm_usage (decision_id)")
    op.execute(
        "CREATE INDEX ix_llm_usage_action_request_id ON llm_usage (action_request_id)"
    )
    op.execute(
        """
        CREATE TABLE kpi_messages (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            event_id bigint NOT NULL UNIQUE
                REFERENCES events(id) ON DELETE RESTRICT,
            tenant_code text NOT NULL
                REFERENCES tenants(code) ON DELETE RESTRICT,
            language reply_language NOT NULL,
            intent decision_intent NOT NULL,
            total_latency_ms integer NOT NULL,
            stages jsonb NOT NULL DEFAULT '{}'::jsonb,
            actions jsonb NOT NULL DEFAULT '[]'::jsonb,
            provider_calls integer NOT NULL DEFAULT 0,
            retries integer NOT NULL DEFAULT 0,
            fallback_used boolean NOT NULL DEFAULT false,
            cache_hit boolean NOT NULL DEFAULT false,
            outcome decision_outcome NOT NULL,
            cost_usd numeric(12, 6) NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now()
        )
        """
    )
    op.execute(
        "CREATE INDEX ix_kpi_messages_tenant_created "
        "ON kpi_messages (tenant_code, created_at)"
    )
    op.execute(
        """
        CREATE TABLE outbox (
            id bigserial PRIMARY KEY,
            topic outbox_topic NOT NULL,
            payload jsonb NOT NULL DEFAULT '{}'::jsonb,
            status outbox_status NOT NULL DEFAULT 'pending',
            claimed_by text,
            claim_expires_at timestamptz,
            attempts integer NOT NULL DEFAULT 0 CHECK (attempts >= 0),
            run_after timestamptz NOT NULL DEFAULT now(),
            created_at timestamptz NOT NULL DEFAULT now(),
            finished_at timestamptz
        ) WITH (
            autovacuum_vacuum_scale_factor = 0.02,
            autovacuum_vacuum_threshold = 100,
            autovacuum_analyze_scale_factor = 0.02,
            autovacuum_analyze_threshold = 100
        )
        """
    )
    op.execute("CREATE INDEX ix_outbox_status_run_after ON outbox (status, run_after)")


def _drop_bookkeeping_tables() -> None:
    op.execute("DROP TABLE outbox")
    op.execute("DROP TABLE kpi_messages")
    op.execute("DROP TABLE llm_usage")
    op.execute("DROP TRIGGER audit_events_append_only ON audit_events")
    op.execute("DROP FUNCTION enforce_audit_events_append_only")
    op.execute("DROP TABLE audit_events")


def _drop_action_tables() -> None:
    op.execute("DROP TABLE provider_calls")
    op.execute("DROP TABLE approvals")
    op.execute("DROP TABLE handovers")
    op.execute("DROP TABLE action_requests")


def _drop_customer_tables() -> None:
    op.execute("DROP TABLE decisions")
    op.execute("DROP TABLE conversations")
    op.execute("DROP TABLE events")
    op.execute("DROP TABLE ingestion_runs")
    op.execute("DROP TABLE orders")


def _drop_core_tables() -> None:
    op.execute("DROP TABLE staff_users")
    op.execute("DROP TABLE policy_versions")
    op.execute("DROP TABLE tenants")


# ---------------------------------------------------------------------------
# Seed baseline rows (SPEC 11): tenants and the four policy versions
# ---------------------------------------------------------------------------

AURORA_V1_CONTENT: str = """# Aurora Fashion - Customer Policy
Updated: 2026-03-01
- Returns: within 7 days of delivery, unworn, with tags.
- Refunds go to the original payment method in 5-7 working days.
- Damaged items: full refund or exchange. Photo required.
"""

AURORA_V2_CONTENT: str = """# Aurora Fashion - Customer Policy
Updated: 2026-03-01
- Returns: within 7 days of delivery, unworn, with tags.
- Refunds go to the original payment method in 5-7 working days.
- Damaged items: full refund or exchange. Photo required.

## Notice (2026-11-15)
- Returns are now accepted within 3 days of delivery for sale items and 10 days for all others.
- Sarees are sale items during December.
"""

BYTEKART_V1_CONTENT: str = """# ByteKart - Customer Policy
Updated: 2026-10-10
- Cancellation: allowed until the order is shipped. After shipping, refuse delivery or request a return.
- Address change: only before shipping.
- Warranty: brand warranty as printed on the box. Support staff must not state a duration.
- Returns: 7 days, sealed box only, except for dead-on-arrival units.
"""

GREENLEAF_V1_CONTENT: str = """# GreenLeaf Grocery - Customer Policy
Updated: 2026-09-01
- Food items cannot be returned. Damaged or expired items are refunded if reported within 24 hours.
- Delivery: 2-3 days in Dhaka, 4-6 days outside Dhaka.
- COD orders can be cancelled any time before delivery.
"""

SEED_POLICY_ROWS: tuple[tuple[str, int, date, str], ...] = (
    ("aurora", 1, date(2026, 3, 1), AURORA_V1_CONTENT),
    ("aurora", 2, date(2026, 11, 15), AURORA_V2_CONTENT),
    ("bytekart", 1, date(2026, 10, 10), BYTEKART_V1_CONTENT),
    ("greenleaf", 1, date(2026, 9, 1), GREENLEAF_V1_CONTENT),
)


def _seed_baseline_rows() -> None:
    op.execute(
        """
        INSERT INTO tenants (code, name) VALUES
            ('aurora', 'Aurora'),
            ('bytekart', 'ByteKart'),
            ('greenleaf', 'GreenLeaf')
        """
    )
    # Parameterized insert (SPEC 14): the policy text travels as a bound
    # value, never inside constructed SQL.
    for tenant_code, version, effective_from, content in SEED_POLICY_ROWS:
        op.get_bind().execute(
            sql_text(
                "INSERT INTO policy_versions (tenant_code, version, content, "
                "effective_from, active, created_by) VALUES (:tenant, :version, "
                ":content, :effective_from, true, 'seed-migration')"
            ),
            {
                "tenant": tenant_code,
                "version": version,
                "content": content,
                "effective_from": effective_from,
            },
        )
