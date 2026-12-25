"""Webhook boundary schemas (SPEC Section 4.1).

Strict parsing at the HTTP boundary: extra fields are tolerated (never
rejected for being present), every required field is typed, and the
normalization happens in the supervisor pipeline, not in the schema.
"""

from pydantic import BaseModel, ConfigDict, Field, StrictInt, model_validator

MAX_EVENT_ID_CHARS: int = 64
"""The event id length cap (SPEC Section 4.1)."""

MAX_STAFF_NOTE_CHARS: int = 500
"""Optional approval note cap keeps audit payloads bounded."""


class WebhookEventIn(BaseModel):
    """One inbound event object; extras ride along without breaking intake."""

    model_config = ConfigDict(extra="allow", strict=True)

    event_id: str = Field(min_length=1, max_length=MAX_EVENT_ID_CHARS)
    tenant: str = Field(min_length=1)
    from_: str = Field(min_length=1, alias="from")
    seq: StrictInt = Field(gt=0)
    sent_at: str = Field(min_length=1)
    text: str = Field(default="")
    voice_ref: str | None = Field(default=None, min_length=1, max_length=64)
    image_ref: str | None = Field(default=None, min_length=1, max_length=64)

    @model_validator(mode="after")
    def validate_content_source(self) -> "WebhookEventIn":
        """Require text or one voice reference, never both (ED-53)."""
        has_text = bool(self.text.strip())
        if self.voice_ref is not None and has_text:
            raise ValueError("provide either text or voice_ref, not both")
        if self.voice_ref is None and not has_text:
            raise ValueError("text or voice_ref is required")
        return self


class WebhookReplyAction(BaseModel):
    """One action entry in the webhook response (SPEC Section 4.1)."""

    model_config = ConfigDict(extra="forbid")

    type: str
    action_id: str | None = None
    order_id: str | None = None
    amount_bdt: int | None = None
    status: str | None = None
    reason: str | None = None


class WebhookResponse(BaseModel):
    """The 200 response shape (SPEC Section 4.1)."""

    model_config = ConfigDict(extra="forbid")

    event_id: str
    status: str
    duplicate: bool
    language: str
    reply: str
    actions: list[WebhookReplyAction] = []
    policy_version: str | None = None
    decision_id: str | None = None


class StaffLoginIn(BaseModel):
    """Staff login payload; credentials are never logged."""

    model_config = ConfigDict(extra="forbid")

    username: str = Field(min_length=1, max_length=128)
    password: str = Field(min_length=1, max_length=256)


class ApprovalNoteIn(BaseModel):
    """Optional note attached to an approval or rejection."""

    model_config = ConfigDict(extra="forbid")

    note: str = Field(default="", max_length=MAX_STAFF_NOTE_CHARS)
