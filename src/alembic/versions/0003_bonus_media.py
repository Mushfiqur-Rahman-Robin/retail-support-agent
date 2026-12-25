"""Bonus media uploads, vision verdicts and media kinds (ED-52, ED-53).

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-25

Additive bonus schema: media_uploads stores short lived customer uploads
referenced by webhook envelopes, and action_requests records the damage photo
verdict and reference before refund approval. Existing columns and rows stay
untouched so a rolling deployment remains backward compatible.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add media upload storage and action request vision columns."""
    op.execute("CREATE TYPE media_kind AS ENUM ('image', 'audio')")
    op.execute(
        "CREATE TYPE vision_verdict AS ENUM "
        "('damaged', 'not_damaged', 'uncertain', 'unavailable')"
    )
    op.execute(
        """
        ALTER TABLE action_requests
            ADD COLUMN vision_verdict vision_verdict,
            ADD COLUMN vision_reason text,
            ADD COLUMN image_reference text,
            ADD COLUMN image_media_type text,
            ADD COLUMN vision_checked_at timestamptz
        """
    )
    op.execute(
        """
        CREATE TABLE media_uploads (
            id uuid PRIMARY KEY,
            tenant_code text NOT NULL
                REFERENCES tenants(code) ON DELETE RESTRICT,
            phone_e164 text NOT NULL,
            kind media_kind NOT NULL,
            media_type text NOT NULL,
            size_bytes integer NOT NULL
                CHECK (size_bytes > 0 AND size_bytes = octet_length(content)),
            sha256 text NOT NULL CHECK (length(sha256) = 64),
            content bytea NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now()
        )
        """
    )
    op.execute(
        "CREATE INDEX ix_media_uploads_owner "
        "ON media_uploads (tenant_code, phone_e164, kind, created_at)"
    )


def downgrade() -> None:
    """Drop media storage and action request vision columns."""
    op.execute("DROP INDEX ix_media_uploads_owner")
    op.execute("DROP TABLE media_uploads")
    op.execute(
        """
        ALTER TABLE action_requests
            DROP COLUMN vision_checked_at,
            DROP COLUMN image_media_type,
            DROP COLUMN image_reference,
            DROP COLUMN vision_reason,
            DROP COLUMN vision_verdict
        """
    )
    op.execute("DROP TYPE vision_verdict")
    op.execute("DROP TYPE media_kind")
