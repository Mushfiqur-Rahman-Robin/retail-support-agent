"""Add optional staff_users tenant scope (ED-45, STF-1).

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-25

The optional tenant_code column constrains brand scoped staff identities at
the datastore layer. Identities without a tenant keep group scope for admin
duties. Additive and nullable so a rolling deploy stays backward compatible.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add the nullable tenant scope column and foreign key."""
    op.add_column(
        "staff_users",
        sa.Column("tenant_code", sa.Text(), nullable=True),
    )
    op.create_foreign_key(
        "fk_staff_users_tenant",
        "staff_users",
        "tenants",
        ["tenant_code"],
        ["code"],
        ondelete="RESTRICT",
    )


def downgrade() -> None:
    """Drop the staff tenant scope foreign key and column."""
    op.drop_constraint("fk_staff_users_tenant", "staff_users", type_="foreignkey")
    op.drop_column("staff_users", "tenant_code")
