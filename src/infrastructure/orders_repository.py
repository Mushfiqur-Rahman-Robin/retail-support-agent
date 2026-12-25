"""Order reads for the lookup handler (FR-06, ED-19).

Every query carries the tenant and the owning phone inside the statement:
an order id that exists elsewhere is indistinguishable from a nonexistent
one (no existence leak, FR-04).
"""

from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from src.domain.ingestion import QualityFlags

SELECT_ORDER_SQL = text(
    """
    SELECT tenant_code, order_id, phone_e164, item, qty, total_bdt, order_date,
           status, payment_method, address, quality_flags
    FROM orders
    WHERE tenant_code = :tenant_code AND order_id = :order_id
      AND phone_e164 = :phone_e164
    """
)

LIST_ORDERS_SQL = text(
    """
    SELECT tenant_code, order_id, phone_e164, item, qty, total_bdt, order_date,
           status, payment_method, address, quality_flags
    FROM orders
    WHERE tenant_code = :tenant_code AND phone_e164 = :phone_e164
    ORDER BY order_date DESC, order_id
    """
)

UPDATE_ORDER_STATUS_SQL = text(
    """
    UPDATE orders
    SET status = :status
    WHERE tenant_code = :tenant_code AND order_id = :order_id
      AND phone_e164 = :phone_e164
    RETURNING tenant_code, order_id, phone_e164, item, qty, total_bdt,
              order_date, status, payment_method, address, quality_flags
    """
)

UPDATE_ORDER_ADDRESS_SQL = text(
    """
    UPDATE orders
    SET address = :address
    WHERE tenant_code = :tenant_code AND order_id = :order_id
      AND phone_e164 = :phone_e164
    RETURNING tenant_code, order_id, phone_e164, item, qty, total_bdt,
              order_date, status, payment_method, address, quality_flags
    """
)


class OwnedOrder:
    """One order row the requesting identity owns, typed for the handler."""

    __slots__ = (
        "address",
        "item",
        "order_date",
        "order_id",
        "payment_method",
        "phone_e164",
        "qty",
        "quality_flags",
        "status",
        "tenant_code",
        "total_bdt",
    )

    def __init__(self, row: Any) -> None:  # noqa: ANN401 - the driver row boundary
        """Convert one driver row into the typed shape."""
        self.tenant_code = str(row.tenant_code)
        self.order_id = str(row.order_id)
        self.phone_e164 = str(row.phone_e164)
        self.item = str(row.item)
        self.qty = int(row.qty)
        self.total_bdt = int(row.total_bdt)
        self.order_date = row.order_date
        self.status = str(row.status)
        self.payment_method = str(row.payment_method)
        self.address = None if row.address is None else str(row.address)
        self.quality_flags = QualityFlags.model_validate(row.quality_flags or {})


class OrdersRepository:
    """Ownership scoped order reads for the lookup handler."""

    def __init__(self, connection: AsyncConnection) -> None:
        """Bind the repository to one connection (one transaction scope)."""
        self._connection = connection

    async def get_owned_order(
        self, tenant_code: str, order_id: str, phone_e164: str
    ) -> OwnedOrder | None:
        """Return the order only when it exists for this identity (FR-04)."""
        rows = await self._connection.execute(
            SELECT_ORDER_SQL,
            {
                "tenant_code": tenant_code,
                "order_id": order_id,
                "phone_e164": phone_e164,
            },
        )
        row = rows.first()
        return None if row is None else OwnedOrder(row)

    async def list_owned_orders(
        self, tenant_code: str, phone_e164: str
    ) -> list[OwnedOrder]:
        """List the identity's own orders for ambiguity handling (EC-A-09)."""
        rows = await self._connection.execute(
            LIST_ORDERS_SQL,
            {
                "tenant_code": tenant_code,
                "phone_e164": phone_e164,
            },
        )
        return [OwnedOrder(row) for row in rows.fetchall()]

    async def update_status(
        self,
        tenant_code: str,
        order_id: str,
        phone_e164: str,
        status: str,
    ) -> OwnedOrder | None:
        """Update one owned order status, returning None when out of scope."""
        rows = await self._connection.execute(
            UPDATE_ORDER_STATUS_SQL,
            {
                "tenant_code": tenant_code,
                "order_id": order_id,
                "phone_e164": phone_e164,
                "status": status,
            },
        )
        row = rows.first()
        return None if row is None else OwnedOrder(row)

    async def update_address(
        self,
        tenant_code: str,
        order_id: str,
        phone_e164: str,
        address: str,
    ) -> OwnedOrder | None:
        """Update one owned order address, returning None when out of scope."""
        rows = await self._connection.execute(
            UPDATE_ORDER_ADDRESS_SQL,
            {
                "tenant_code": tenant_code,
                "order_id": order_id,
                "phone_e164": phone_e164,
                "address": address,
            },
        )
        row = rows.first()
        return None if row is None else OwnedOrder(row)
