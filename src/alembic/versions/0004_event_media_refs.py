"""Persist media references on events for pre-decision dedup collisions (ED-52, ED-53).

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-25

Duplicate media deliveries can arrive after the winner inserted the event
row but before its decision commits. Storing the voice and image references
on the event lets the intake resolve media identity, exact replay and media
collisions without calling a provider again.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add nullable media reference columns to events."""
    op.add_column("events", sa.Column("voice_reference", sa.Text(), nullable=True))
    op.add_column("events", sa.Column("image_reference", sa.Text(), nullable=True))


def downgrade() -> None:
    """Drop the media reference columns from events."""
    op.drop_column("events", "image_reference")
    op.drop_column("events", "voice_reference")
