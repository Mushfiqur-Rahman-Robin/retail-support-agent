"""Staff identity provisioning from configuration into staff_users (ED-25).

The staff page and approvals API need the staff_users row for approval
foreign keys and audit provenance. Configuration remains the source of truth:
startup sync mirrors the configured identities into the table without
logging any credential material.
"""

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from src.config import Settings

UPSERT_STAFF_SQL = text(
    """
    INSERT INTO staff_users (username, role, password_hash, active, tenant_code)
    VALUES (:username, :role, :password_hash, :active, :tenant_code)
    ON CONFLICT (username) DO UPDATE
    SET role = EXCLUDED.role,
        password_hash = EXCLUDED.password_hash,
        active = EXCLUDED.active,
        tenant_code = EXCLUDED.tenant_code
    """
)


async def sync_staff_users(engine: AsyncEngine, settings: Settings) -> None:
    """Mirror configured staff identities into staff_users idempotently."""
    async with engine.begin() as connection:
        for user in settings.staff_users:
            await connection.execute(
                UPSERT_STAFF_SQL,
                {
                    "username": user.username,
                    "role": user.role.value,
                    "password_hash": user.password_hash.get_secret_value(),
                    "active": user.active,
                    "tenant_code": user.tenant_code,
                },
            )
