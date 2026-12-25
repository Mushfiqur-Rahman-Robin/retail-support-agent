"""Confirmation gate primitives (ED-16, ED-26, SPEC Section 12.4).

A quoted action is stored on the conversation row (single pending action,
TTL) and executes only on the customer's deterministic affirmative. The
match is exact token comparison, never an LLM judgment: a wrong intent costs
at most one awkward turn, never a moved taka. Token comparison ignores case
and surrounding whitespace so a capitalized reply still confirms, while
anything else (yes please, yesss, ok) does not.
"""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from src.domain.language import Language
from src.domain.templates import render_template

NEGATIVE_TOKENS: tuple[str, ...] = (
    "no",
    "n",
    "na",
    "nope",
    "cancel",
    "cancel it",
    "don't",
    "dont",
    "do not",
    "stop",
    "না",
    "না।",
)
"""Deterministic decline tokens for a quoted action (EC-A-14, EV-39)."""


class PendingQuote(BaseModel):
    """One quoted action awaiting the customer's deterministic affirmative."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    action_type: str = Field(min_length=1)
    order_id: str = Field(min_length=1)
    item: str
    amount_bdt: int | None = Field(default=None, ge=0)
    idempotency_key: str = Field(min_length=1)
    action_request_id: str | None = None


class PendingQuoteState(BaseModel):
    """The raw pending quote row including its expiry timestamp."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    quote: PendingQuote | None = None
    expires_at: datetime | None = None

    def is_expired(self, now: datetime) -> bool:
        """Whether the stored quote has lapsed at the supplied time."""
        if self.quote is None:
            return False
        return self.expires_at is not None and self.expires_at <= now


CONFIRMATION_SUMMARIES: dict[Language, str] = {
    Language.EN: "cancel order {order_id} ({item})",
    Language.BANGLISH: "order {order_id} ({item}) cancel",
    Language.BN: "অর্ডার {order_id} ({item}) বাতিল",
}
"""The action summary per register, localized (SPEC 12.4 quote content)."""

REFUND_SUMMARIES: dict[Language, str] = {
    Language.EN: "refund {amount_bdt} BDT for order {order_id} ({item})",
    Language.BANGLISH: "order {order_id} ({item}) er {amount_bdt} taka refund",
    Language.BN: "অর্ডার {order_id} ({item}) এর {amount_bdt} টাকা রিফান্ড",
}


def build_confirmation_quote(quote: PendingQuote, language: Language) -> str:
    """Render the confirmation quote text in the customer's language."""
    if quote.amount_bdt is not None:
        summary = REFUND_SUMMARIES[language].format(
            order_id=quote.order_id, item=quote.item, amount_bdt=quote.amount_bdt
        )
    else:
        summary = CONFIRMATION_SUMMARIES[language].format(
            order_id=quote.order_id, item=quote.item
        )
    return render_template("confirmation-quote", language, action_summary=summary)


def is_affirmative(text: str, affirmative_tokens: tuple[str, ...]) -> bool:
    """Whether the message is exactly one configured affirmative token.

    The match is deterministic: trim and case fold, then exact equality
    against one token. Anything else declines (EC-M-20).
    """
    candidate = text.strip().casefold()
    return any(candidate == token.casefold() for token in affirmative_tokens)


def is_decline(text: str) -> bool:
    """Whether the message is an explicit deterministic decline (EC-A-14)."""
    candidate = text.strip().casefold().rstrip(".!?।")
    if candidate in {token.casefold().rstrip(".!?।") for token in NEGATIVE_TOKENS}:
        return True
    return candidate.startswith(("no ", "don't ", "do not ", "না "))
