"""Persist message content types and media usage call types (ED-64, ED-65).

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-26

Additive schema for the conversation type audit and media cost accounting:

- events gains message_type (text, image, voice, mixed) and message_kinds
  (one or more of text, image, voice), with a consistency check and a
  tenant scoped index. Existing events are backfilled from their stored text
  and media references.
- llm_call_type gains vision and speech so media call usage can be persisted
  in llm_usage and aggregated with text and embedding spend.

Existing columns and rows stay backward compatible. The enum additions are
left in place on downgrade because PostgreSQL cannot drop an enum value in
place without rebuilding dependent types; the added event columns and types
are dropped cleanly.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add message type columns and media call type enum values."""
    op.execute("CREATE TYPE message_type AS ENUM ('text', 'image', 'voice', 'mixed')")
    op.execute("CREATE TYPE message_kind AS ENUM ('text', 'image', 'voice')")
    op.execute("ALTER TYPE llm_call_type ADD VALUE IF NOT EXISTS 'vision'")
    op.execute("ALTER TYPE llm_call_type ADD VALUE IF NOT EXISTS 'speech'")
    op.execute(
        """
        ALTER TABLE events
            ADD COLUMN message_type message_type NOT NULL DEFAULT 'text',
            ADD COLUMN message_kinds message_kind[] NOT NULL
                DEFAULT ARRAY['text']::message_kind[]
        """
    )
    op.execute(
        """
        WITH classified AS (
            SELECT id,
                (
                    text <> ''
                    AND (
                        voice_reference IS NULL
                        OR position(E'\\nCustomer typed note: ' in text) > 0
                    )
                ) AS has_text,
                (image_reference IS NOT NULL) AS has_image,
                (voice_reference IS NOT NULL) AS has_voice
            FROM events
        ),
        kinds AS (
            SELECT id,
                CASE
                    WHEN has_text AND has_image AND has_voice THEN
                        ARRAY['text', 'image', 'voice']::message_kind[]
                    WHEN has_text AND has_image THEN
                        ARRAY['text', 'image']::message_kind[]
                    WHEN has_text AND has_voice THEN
                        ARRAY['text', 'voice']::message_kind[]
                    WHEN has_image AND has_voice THEN
                        ARRAY['image', 'voice']::message_kind[]
                    WHEN has_text THEN ARRAY['text']::message_kind[]
                    WHEN has_image THEN ARRAY['image']::message_kind[]
                    WHEN has_voice THEN ARRAY['voice']::message_kind[]
                    ELSE ARRAY['text']::message_kind[]
                END AS kinds
            FROM classified
        )
        UPDATE events e
        SET message_kinds = k.kinds,
            message_type = CASE
                WHEN cardinality(k.kinds) > 1 THEN 'mixed'::message_type
                ELSE k.kinds[1]::text::message_type
            END
        FROM kinds k
        WHERE e.id = k.id
        """
    )
    op.execute(
        """
        ALTER TABLE events
            ADD CONSTRAINT events_message_kind_consistency CHECK (
                cardinality(message_kinds) BETWEEN 1 AND 3
                AND (
                    (
                        message_type = 'mixed'
                        AND cardinality(message_kinds) > 1
                    )
                    OR (
                        message_type IN ('text', 'image', 'voice')
                        AND cardinality(message_kinds) = 1
                        AND message_type::text = message_kinds[1]::text
                    )
                )
            )
        """
    )
    op.execute(
        "CREATE INDEX ix_events_tenant_message_type "
        "ON events (tenant_code, message_type)"
    )


def downgrade() -> None:
    """Drop message type columns and types; leave the call type values."""
    op.execute("DROP INDEX ix_events_tenant_message_type")
    op.execute("ALTER TABLE events DROP CONSTRAINT events_message_kind_consistency")
    op.execute(
        """
        ALTER TABLE events
            DROP COLUMN message_kinds,
            DROP COLUMN message_type
        """
    )
    op.execute("DROP TYPE message_kind")
    op.execute("DROP TYPE message_type")
