"""Domain value enums mirroring the database bounded sets (SPEC Section 6).

The database stores these as Postgres enum types; the domain mirrors the
value sets so parsing and cleaning reject anything outside them before a row
ever reaches the persistence boundary. Values map by name to the Postgres
enums created by the initial migration.
"""

from enum import StrEnum


class OrderStatus(StrEnum):
    """Order lifecycle status, from SPEC Section 6 orders.status."""

    PLACED = "placed"
    PACKED = "packed"
    SHIPPED = "shipped"
    DELIVERED = "delivered"
    CANCELLED = "cancelled"
    UNKNOWN = "unknown"


class PaymentMethod(StrEnum):
    """Order payment method, from SPEC Section 6 orders.payment_method."""

    BKASH = "bkash"
    CARD = "card"
    COD = "cod"
