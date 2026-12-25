"""Typed action summaries passed from handlers to the webhook response (FR-19).

Each effectful or quoted action carries its type, action id (when a row
exists), order id, amount, status and reason exactly as the SPEC 4.1
response shape requires.
"""

from pydantic import BaseModel, ConfigDict


class ActionSummary(BaseModel):
    """One action entry returned in the webhook response."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    type: str
    action_id: str | None = None
    order_id: str | None = None
    amount_bdt: int | None = None
    status: str | None = None
    reason: str | None = None


class HandlerOutcome(BaseModel):
    """What a capability handler decided to say and do for one intent."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    reply: str
    intent: str
    outcome: str
    actions: tuple[ActionSummary, ...] = ()
    allowed_order_ids: tuple[str, ...] = ()
    resolved_facts_text: str = ""
    check_warranty_duration: bool = False
    cacheable_generic: bool = False
    order_refs: tuple[str, ...] = ()
    quote_pending: bool = False
