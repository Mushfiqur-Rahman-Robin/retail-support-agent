"""Constraint and append-only enforcement tests (DATA-1, FR-19).

Every test runs inside a transaction that is rolled back afterwards, so the
dev database carries no test residue. The assertions cover the constraints
the ticket names: primary keys, the event uniqueness pair, the idempotency
key uniqueness, foreign keys that refuse orphans, and the database level
append only enforcement on audit_events.
"""

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncConnection

pytestmark = pytest.mark.integration


async def _tenant_code(connection: AsyncConnection) -> str:
    rows = await connection.execute(text("SELECT code FROM tenants ORDER BY code"))
    tenant_code = rows.scalars().first()
    assert tenant_code is not None
    return str(tenant_code)


async def _insert_seed_policy_version(connection: AsyncConnection) -> int:
    rows = await connection.execute(
        text("SELECT id FROM policy_versions ORDER BY tenant_code, version LIMIT 1")
    )
    return int(rows.scalar_one())


async def _insert_order(
    connection: AsyncConnection,
    tenant_code: str,
    order_id: str = "ORD-9000",
) -> None:
    await connection.execute(
        text(
            "INSERT INTO orders (tenant_code, order_id, phone_e164, item, qty, "
            "total_bdt, order_date, status, payment_method) "
            "VALUES (:tenant, :order_id, '+8801711111111', 'Test item', 1, "
            "500, DATE '2026-12-20', 'placed', 'bkash')"
        ),
        {"tenant": tenant_code, "order_id": order_id},
    )


async def _insert_event(
    connection: AsyncConnection,
    tenant_code: str,
    event_id: str = "e-test-1",
    seq: int = 1,
) -> int:
    rows = await connection.execute(
        text(
            "INSERT INTO events (tenant_code, event_id, from_phone_e164, seq, "
            "sent_at, text) VALUES (:tenant, :event_id, '+8801711111111', "
            ":seq, now(), 'test message') RETURNING id"
        ),
        {"tenant": tenant_code, "event_id": event_id, "seq": seq},
    )
    return int(rows.scalar_one())


class TestPrimaryKeyAndUniqueness:
    async def test_duplicate_order_across_tenants_is_allowed(
        self, database_connection: AsyncConnection
    ) -> None:
        tenant = await _tenant_code(database_connection)
        await _insert_order(database_connection, tenant)
        rows = await database_connection.execute(
            text(
                "INSERT INTO orders (tenant_code, order_id, phone_e164, item, "
                "qty, total_bdt, order_date, status, payment_method) "
                "SELECT 'greenleaf', order_id, phone_e164, item, qty, "
                "total_bdt, order_date, status, payment_method FROM orders "
                "WHERE tenant_code = :tenant LIMIT 1 RETURNING order_id"
            ),
            {"tenant": tenant},
        )
        assert rows.scalar_one() == "ORD-9000"

    async def test_duplicate_order_in_one_tenant_raises(
        self, database_connection: AsyncConnection
    ) -> None:
        tenant = await _tenant_code(database_connection)
        await _insert_order(database_connection, tenant)
        with pytest.raises(IntegrityError):
            await _insert_order(database_connection, tenant)

    async def test_duplicate_event_in_one_tenant_raises(
        self, database_connection: AsyncConnection
    ) -> None:
        tenant = await _tenant_code(database_connection)
        await _insert_event(database_connection, tenant)
        with pytest.raises(IntegrityError):
            await _insert_event(database_connection, tenant)

    async def test_same_event_id_in_another_tenant_is_allowed(
        self, database_connection: AsyncConnection
    ) -> None:
        await _insert_event(database_connection, "aurora", "e-test-cross")
        rows = await database_connection.execute(
            text(
                "INSERT INTO events (tenant_code, event_id, from_phone_e164, "
                "seq, sent_at, text) VALUES ('bytekart', 'e-test-cross', "
                "'+8801711111111', 1, now(), 'test') RETURNING id"
            )
        )
        assert rows.scalar_one() is not None

    async def test_duplicate_idempotency_key_raises(
        self, database_connection: AsyncConnection
    ) -> None:
        tenant = await _tenant_code(database_connection)
        policy_id = await _insert_seed_policy_version(database_connection)
        await _insert_order(database_connection, tenant)
        event_id = await _insert_event(database_connection, tenant)
        base_insert = (
            "INSERT INTO action_requests (tenant_code, order_tenant_code, "
            "order_id, customer_phone_e164, type, amount_bdt, reason, status, "
            "idempotency_key, threshold_bdt, requesting_event_id, "
            "policy_version_id) VALUES (:tenant, :tenant, 'ORD-9000', "
            "'+8801711111111', 'refund', 500, 'damaged', 'pending_approval', "
            ":key, 2000, :event_id, :policy_id)"
        )
        parameters = {
            "tenant": tenant,
            "key": "idem-test-key-1",
            "event_id": event_id,
            "policy_id": policy_id,
        }
        await database_connection.execute(text(base_insert), parameters)
        with pytest.raises(IntegrityError):
            await database_connection.execute(text(base_insert), parameters)


class TestCheckConstraints:
    async def test_negative_order_total_raises(
        self, database_connection: AsyncConnection
    ) -> None:
        tenant = await _tenant_code(database_connection)
        await _insert_order(database_connection, tenant)
        with pytest.raises(IntegrityError):
            await database_connection.execute(
                text(
                    "INSERT INTO orders (tenant_code, order_id, phone_e164, "
                    "item, qty, total_bdt, order_date, status, payment_method)"
                    " VALUES (:tenant, 'ORD-9001', '+8801711111111', 'Item', "
                    "1, -13600, DATE '2026-12-20', 'placed', 'bkash')"
                ),
                {"tenant": tenant},
            )

    async def test_zero_quantity_raises(
        self, database_connection: AsyncConnection
    ) -> None:
        tenant = await _tenant_code(database_connection)
        await _insert_order(database_connection, tenant)
        with pytest.raises(IntegrityError):
            await database_connection.execute(
                text(
                    "INSERT INTO orders (tenant_code, order_id, phone_e164, "
                    "item, qty, total_bdt, order_date, status, payment_method)"
                    " VALUES (:tenant, 'ORD-9002', '+8801711111111', 'Item', "
                    "0, 500, DATE '2026-12-20', 'placed', 'bkash')"
                ),
                {"tenant": tenant},
            )

    async def test_non_positive_event_seq_raises(
        self, database_connection: AsyncConnection
    ) -> None:
        tenant = await _tenant_code(database_connection)
        with pytest.raises(IntegrityError):
            await _insert_event(database_connection, tenant, "e-test-seq", seq=0)


class TestForeignKeysRefuseOrphans:
    async def test_action_request_without_its_order_raises(
        self, database_connection: AsyncConnection
    ) -> None:
        tenant = await _tenant_code(database_connection)
        policy_id = await _insert_seed_policy_version(database_connection)
        event_id = await _insert_event(database_connection, tenant)
        with pytest.raises(IntegrityError):
            await database_connection.execute(
                text(
                    "INSERT INTO action_requests (tenant_code, "
                    "order_tenant_code, order_id, customer_phone_e164, type, "
                    "amount_bdt, reason, status, idempotency_key, "
                    "threshold_bdt, requesting_event_id, policy_version_id) "
                    "VALUES (:tenant, :tenant, 'ORD-MISSING', "
                    "'+8801711111111', 'refund', 500, 'damaged', "
                    "'pending_approval', 'idem-orphan-1', 2000, :event_id, "
                    ":policy_id)"
                ),
                {
                    "tenant": tenant,
                    "event_id": event_id,
                    "policy_id": policy_id,
                },
            )

    async def test_decision_without_its_event_raises(
        self, database_connection: AsyncConnection
    ) -> None:
        tenant = await _tenant_code(database_connection)
        with pytest.raises(IntegrityError):
            await database_connection.execute(
                text(
                    "INSERT INTO decisions (event_id, tenant_code, intent, "
                    "language, guardrail_in, outcome) VALUES (999999999, "
                    ":tenant, 'order_status', 'en', 'pass', 'answered')"
                ),
                {"tenant": tenant},
            )

    async def test_deleting_a_referenced_tenant_raises(
        self, database_connection: AsyncConnection
    ) -> None:
        tenant = await _tenant_code(database_connection)
        with pytest.raises(DBAPIError):
            await database_connection.execute(
                text("DELETE FROM tenants WHERE code = :tenant"),
                {"tenant": tenant},
            )


class TestAuditAppendOnly:
    async def _insert_audit_row(
        self, connection: AsyncConnection, tenant_code: str
    ) -> int:
        rows = await connection.execute(
            text(
                "INSERT INTO audit_events (actor_type, actor_id, tenant_code, "
                "action) VALUES ('system', 'test', :tenant, 'test_action') "
                "RETURNING id"
            ),
            {"tenant": tenant_code},
        )
        return int(rows.scalar_one())

    async def test_update_on_audit_events_raises(
        self, database_connection: AsyncConnection
    ) -> None:
        tenant = await _tenant_code(database_connection)
        audit_id = await self._insert_audit_row(database_connection, tenant)
        with pytest.raises(DBAPIError, match="append only"):
            await database_connection.execute(
                text(
                    "UPDATE audit_events SET action = 'tampered' WHERE id = :audit_id"
                ),
                {"audit_id": audit_id},
            )

    async def test_delete_on_audit_events_raises(
        self, database_connection: AsyncConnection
    ) -> None:
        tenant = await _tenant_code(database_connection)
        audit_id = await self._insert_audit_row(database_connection, tenant)
        with pytest.raises(DBAPIError, match="append only"):
            await database_connection.execute(
                text("DELETE FROM audit_events WHERE id = :audit_id"),
                {"audit_id": audit_id},
            )

    async def test_insert_on_audit_events_still_works(
        self, database_connection: AsyncConnection
    ) -> None:
        tenant = await _tenant_code(database_connection)
        audit_id = await self._insert_audit_row(database_connection, tenant)
        assert audit_id > 0
