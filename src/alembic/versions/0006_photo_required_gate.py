"""Add explicit damage photo requirement flag to action requests (ED-67).

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-26

The client policy states that damaged item refunds require a photo and
the bonus brief requires a vision check before a refund goes to approval.
Store the requirement on each refund request so intake and staff approval
enforce the same rule and provenance exposes it. Existing rows default to
false so legacy rows remain readable during an expand then contract rollout.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add the photo requirement boolean to action_requests."""
    op.execute(
        "ALTER TABLE action_requests "
        "ADD COLUMN is_photo_required boolean NOT NULL DEFAULT false"
    )


def downgrade() -> None:
    """Drop the photo requirement boolean from action_requests."""
    op.execute("ALTER TABLE action_requests DROP COLUMN is_photo_required")
