"""Intake persistence: events, conversations, decisions (FR-02, FR-03, FR-19).

Every query is scoped by construction (tenant inside the query, ED-19). The
database unique constraint on (tenant, event_id) is the dedup authority: the
first delivery wins, an exact redelivery replays the stored outcome, a
content collision is rejected, and a concurrent race loses cleanly and reads
the committed result (FR-02).
"""

import json
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import Row, text
from sqlalchemy.ext.asyncio import AsyncConnection

INSERT_EVENT_SQL = text(
    """
    INSERT INTO events (tenant_code, event_id, from_phone_e164, seq, sent_at,
                        text, status)
    VALUES (:tenant_code, :event_id, :from_phone_e164, :seq, :sent_at, :text,
            'received')
    RETURNING id
    """
)

SELECT_EVENT_SQL = text(
    """
    SELECT id, tenant_code, event_id, from_phone_e164, seq, sent_at, text,
           status
    FROM events
    WHERE tenant_code = :tenant_code AND event_id = :event_id
    """
)

SELECT_TENANT_SQL = text("SELECT code FROM tenants WHERE code = :code")

SELECT_CONVERSATION_FOR_UPDATE_SQL = text(
    """
    SELECT tenant_code, phone_e164, last_seq, claim_token, claim_expires_at
    FROM conversations
    WHERE tenant_code = :tenant_code AND phone_e164 = :phone_e164
    FOR UPDATE
    """
)

INSERT_CONVERSATION_SQL = text(
    """
    INSERT INTO conversations (tenant_code, phone_e164, last_seq, last_event_at)
    VALUES (:tenant_code, :phone_e164, 0, now())
    ON CONFLICT DO NOTHING
    """
)

UPDATE_CONVERSATION_SEQ_SQL = text(
    """
    UPDATE conversations
    SET last_seq = GREATEST(last_seq, :seq), last_event_at = now()
    WHERE tenant_code = :tenant_code AND phone_e164 = :phone_e164
    """
)

RESET_CONVERSATION_SEQ_SQL = text(
    """
    UPDATE conversations
    SET last_seq = :seq, last_event_at = now()
    WHERE tenant_code = :tenant_code AND phone_e164 = :phone_e164
    """
)

INSERT_DECISION_SQL = text(
    """
    INSERT INTO decisions (event_id, tenant_code, intent, language,
                           language_confidence, prompt_versions, steps,
                           guardrail_in, guardrail_out, outcome, reply)
    VALUES (:event_id, :tenant_code, :intent, :language,
            :language_confidence, CAST(:prompt_versions AS jsonb),
            CAST(:steps AS jsonb), :guardrail_in, :guardrail_out, :outcome,
            :reply)
    RETURNING id
    """
)

SELECT_DECISION_FOR_EVENT_SQL = text(
    """
    SELECT d.id, d.intent, d.language, d.language_confidence, d.guardrail_in,
           d.guardrail_out, d.outcome, d.reply
    FROM decisions d
    JOIN events e ON e.id = d.event_id
    WHERE e.tenant_code = :tenant_code AND e.event_id = :event_id
    ORDER BY d.id
    LIMIT 1
    """
)

MARK_EVENT_STATUS_SQL = text(
    """
    UPDATE events SET status = :status
    WHERE tenant_code = :tenant_code AND event_id = :event_id
    """
)

INSERT_AUDIT_EVENT_SQL = text(
    """
    INSERT INTO audit_events (actor_type, actor_id, tenant_code, event_id, action, payload)
    VALUES (:actor_type, :actor_id, :tenant_code, :event_id, :action,
            CAST(:payload AS jsonb))
    """
)

SELECT_LAST_CONFIDENT_LANGUAGE_SQL = text(
    """
    SELECT d.language
    FROM decisions d
    JOIN events e ON e.id = d.event_id
    WHERE e.tenant_code = :tenant_code AND e.from_phone_e164 = :phone_e164
      AND d.language_confidence >= :confidence_floor
    ORDER BY d.id DESC
    LIMIT 1
    """
)

SET_PENDING_QUOTE_SQL = text(
    """
    UPDATE conversations
    SET pending_action_json = CAST(:pending_action AS jsonb),
        pending_expires_at = :pending_expires_at
    WHERE tenant_code = :tenant_code AND phone_e164 = :phone_e164
    """
)

CLEAR_PENDING_QUOTE_SQL = text(
    """
    UPDATE conversations
    SET pending_action_json = NULL, pending_expires_at = NULL
    WHERE tenant_code = :tenant_code AND phone_e164 = :phone_e164
    """
)

SELECT_PENDING_QUOTE_SQL = text(
    """
    SELECT pending_action_json, pending_expires_at
    FROM conversations
    WHERE tenant_code = :tenant_code AND phone_e164 = :phone_e164
    """
)

SELECT_FIRST_EVENT_SENT_AT_SQL = text(
    """
    SELECT min(sent_at) FROM events
    WHERE tenant_code = :tenant_code AND from_phone_e164 = :phone_e164
    """
)


class StoredEvent:
    """One stored event row, typed for the intake path."""

    __slots__ = (
        "event_id",
        "from_phone_e164",
        "id",
        "sent_at",
        "seq",
        "status",
        "tenant_code",
        "text_content",
    )

    def __init__(self, row: Row[Any]) -> None:
        """Convert one driver row into the typed shape (the boundary owns Any)."""
        self.id = int(row.id)
        self.tenant_code = str(row.tenant_code)
        self.event_id = str(row.event_id)
        self.from_phone_e164 = str(row.from_phone_e164)
        self.seq = int(row.seq)
        self.sent_at = row.sent_at
        self.text_content = str(row.text)
        self.status = str(row.status)


class StoredDecision:
    """One stored decision row, typed for the replay path."""

    __slots__ = (
        "guardrail_in",
        "guardrail_out",
        "id",
        "intent",
        "language",
        "language_confidence",
        "outcome",
        "reply",
    )

    def __init__(self, row: Row[Any]) -> None:
        """Convert one driver row into the typed shape (the boundary owns Any)."""
        self.id = int(row.id)
        self.intent = str(row.intent)
        self.language = str(row.language)
        self.language_confidence = float(row.language_confidence)
        self.guardrail_in = str(row.guardrail_in)
        self.guardrail_out = (
            None if row.guardrail_out is None else str(row.guardrail_out)
        )
        self.outcome = str(row.outcome)
        self.reply = str(row.reply)


class IntakeRepository:
    """Database reads and writes for the intake stations."""

    def __init__(self, connection: AsyncConnection) -> None:
        """Bind the repository to one connection (one transaction scope)."""
        self._connection = connection

    async def tenant_exists(self, tenant_code: str) -> bool:
        """Whether the tenant code is a known tenant (unknown spoofing is rejected)."""
        rows = await self._connection.execute(SELECT_TENANT_SQL, {"code": tenant_code})
        return rows.first() is not None

    async def insert_event(
        self,
        tenant_code: str,
        event_id: str,
        phone_e164: str,
        seq: int,
        sent_at: datetime,
        text_content: str,
    ) -> int:
        """Insert one event row, returning its id.

        Raises IntegrityError on the unique (tenant, event_id) constraint:
        the caller resolves that race by reading the stored row (FR-02).
        """
        rows = await self._connection.execute(
            INSERT_EVENT_SQL,
            {
                "tenant_code": tenant_code,
                "event_id": event_id,
                "from_phone_e164": phone_e164,
                "seq": seq,
                "sent_at": sent_at,
                "text": text_content,
            },
        )
        return int(rows.scalar_one())

    async def get_event(self, tenant_code: str, event_id: str) -> StoredEvent | None:
        """Read one stored event row, or None when absent."""
        rows = await self._connection.execute(
            SELECT_EVENT_SQL, {"tenant_code": tenant_code, "event_id": event_id}
        )
        row = rows.first()
        return None if row is None else StoredEvent(row)

    async def ensure_conversation(self, tenant_code: str, phone_e164: str) -> None:
        """Create the conversation row when it does not exist yet."""
        await self._connection.execute(
            INSERT_CONVERSATION_SQL,
            {"tenant_code": tenant_code, "phone_e164": phone_e164},
        )

    async def claim_conversation(self, tenant_code: str, phone_e164: str) -> int:
        """Claim the conversation row for exclusive processing (AC-03.3).

        SELECT FOR UPDATE serializes workers per conversation while cross
        conversation parallelism stays free (FR-03). Returns the last
        processed seq.
        """
        await self.ensure_conversation(tenant_code, phone_e164)
        rows = await self._connection.execute(
            SELECT_CONVERSATION_FOR_UPDATE_SQL,
            {"tenant_code": tenant_code, "phone_e164": phone_e164},
        )
        row = rows.first()
        if row is None:
            return 0
        return int(row.last_seq)

    async def advance_conversation(
        self, tenant_code: str, phone_e164: str, seq: int
    ) -> None:
        """Record the processed seq on the conversation row (never regress)."""
        await self._connection.execute(
            UPDATE_CONVERSATION_SEQ_SQL,
            {
                "tenant_code": tenant_code,
                "phone_e164": phone_e164,
                "seq": seq,
            },
        )

    async def reset_conversation_seq(
        self, tenant_code: str, phone_e164: str, seq: int
    ) -> None:
        """Reset the conversation counter after an audited seq reset (EC-M-18)."""
        await self._connection.execute(
            RESET_CONVERSATION_SEQ_SQL,
            {
                "tenant_code": tenant_code,
                "phone_e164": phone_e164,
                "seq": seq,
            },
        )

    async def record_decision(
        self,
        event_db_id: int,
        tenant_code: str,
        intent: str,
        language: str,
        language_confidence: float,
        prompt_versions: dict[str, str],
        steps: list[dict[str, object]],
        guardrail_in: str,
        outcome: str,
        reply: str,
    ) -> int:
        """Write the decision audit record and return its id (FR-19)."""
        rows = await self._connection.execute(
            INSERT_DECISION_SQL,
            {
                "event_id": event_db_id,
                "tenant_code": tenant_code,
                "intent": intent,
                "language": language,
                "language_confidence": language_confidence,
                "prompt_versions": json.dumps(prompt_versions),
                "steps": json.dumps(steps),
                "guardrail_in": guardrail_in,
                "guardrail_out": None,
                "outcome": outcome,
                "reply": reply,
            },
        )
        return int(rows.scalar_one())

    async def get_decision_for_event(
        self, tenant_code: str, event_id: str
    ) -> StoredDecision | None:
        """Read the stored decision of one event for duplicate replay.

        The tenant scope sits inside the query by construction (FR-04).
        """
        rows = await self._connection.execute(
            SELECT_DECISION_FOR_EVENT_SQL,
            {"tenant_code": tenant_code, "event_id": event_id},
        )
        row = rows.first()
        return None if row is None else StoredDecision(row)

    async def get_last_confident_language(
        self, tenant_code: str, phone_e164: str, confidence_floor: float
    ) -> str | None:
        """Return the conversation's last confident language (ED-08 fallback chain)."""
        rows = await self._connection.execute(
            SELECT_LAST_CONFIDENT_LANGUAGE_SQL,
            {
                "tenant_code": tenant_code,
                "phone_e164": phone_e164,
                "confidence_floor": confidence_floor,
            },
        )
        row = rows.first()
        return None if row is None else str(row[0])

    async def get_first_event_sent_at(
        self, tenant_code: str, phone_e164: str
    ) -> datetime | None:
        """Return the conversation's first event time for the seq reset check (EC-M-18)."""
        rows = await self._connection.execute(
            SELECT_FIRST_EVENT_SENT_AT_SQL,
            {"tenant_code": tenant_code, "phone_e164": phone_e164},
        )
        row = rows.first()
        return None if row is None else row[0]

    async def set_pending_quote(
        self,
        tenant_code: str,
        phone_e164: str,
        pending_action: dict[str, object],
        pending_expires_at: datetime,
    ) -> None:
        """Store the single pending quoted action with its TTL (ED-26).

        A re-quoted action replaces any older pending one: this write is
        unconditional, matching the single pending action per conversation
        rule.
        """
        await self._connection.execute(
            SET_PENDING_QUOTE_SQL,
            {
                "tenant_code": tenant_code,
                "phone_e164": phone_e164,
                "pending_action": json.dumps(pending_action),
                "pending_expires_at": pending_expires_at,
            },
        )

    async def clear_pending_quote(self, tenant_code: str, phone_e164: str) -> None:
        """Clear the pending quoted action (lapse, decline or execution)."""
        await self._connection.execute(
            CLEAR_PENDING_QUOTE_SQL,
            {"tenant_code": tenant_code, "phone_e164": phone_e164},
        )

    async def get_pending_quote(
        self, tenant_code: str, phone_e164: str
    ) -> dict[str, object] | None:
        """Return the unexpired pending quoted action, or None when lapsed.

        An expired quote reads as absent: the TTL lapse is the recorded
        decision (EC-A-14), the clearing itself is the caller's explicit
        transaction step.
        """
        rows = await self._connection.execute(
            SELECT_PENDING_QUOTE_SQL,
            {"tenant_code": tenant_code, "phone_e164": phone_e164},
        )
        row = rows.first()
        if row is None:
            return None
        pending_action = row[0]
        pending_expires_at = row[1]
        if pending_action is None:
            return None
        if pending_expires_at is not None and pending_expires_at <= datetime.now(
            tz=UTC
        ):
            return None
        loaded: dict[str, object] = json.loads(pending_action)
        return loaded

    async def mark_event_status(
        self, tenant_code: str, event_id: str, status: str
    ) -> None:
        """Record the delivery outcome on the event row (SPEC Section 6)."""
        await self._connection.execute(
            MARK_EVENT_STATUS_SQL,
            {"tenant_code": tenant_code, "event_id": event_id, "status": status},
        )

    async def record_collision_audit(
        self,
        tenant_code: str,
        event_db_id: int,
        details: dict[str, object],
    ) -> None:
        """Write the collision audit record (AC-02.3)."""
        await self._connection.execute(
            INSERT_AUDIT_EVENT_SQL,
            {
                "actor_type": "system",
                "actor_id": "intake",
                "tenant_code": tenant_code,
                "event_id": event_db_id,
                "action": "duplicate_collision",
                "payload": json.dumps(details),
            },
        )


def is_event_collision(
    stored: StoredEvent,
    phone_e164: str,
    seq: int,
    sent_at: datetime,
    text_content: str,
) -> bool:
    """Whether a same (tenant, event_id) delivery carries different content (EC-M-14)."""
    return (
        stored.from_phone_e164 != phone_e164
        or stored.seq != seq
        or stored.text_content != text_content
        or stored.sent_at != sent_at
    )
