"""Handover handler: creates or acknowledges the conversation handover (FR-10).

Duplicate handover requests in one conversation are acknowledged without a
second record (EC-A-10). Policy silent and undecidable cases route here
through the same handler, so no case dies silently and staff see the reason.
"""

from sqlalchemy.ext.asyncio import AsyncConnection

from src.domain.actions import ActionSummary, HandlerOutcome
from src.domain.language import Language
from src.domain.templates import render_template
from src.infrastructure.audit_repository import AuditRepository
from src.infrastructure.handover_repository import HandoverRepository
from src.observability import SpanName, observe_span

FRUSTRATION_MARKERS: tuple[str, ...] = (
    "third time",
    "frustrat",
    "angry",
    "fed up",
    "khal",
    "rag",
    "বারবার",
    "তৃতীয়",
    "বিরক্ত",
)
"""Signals that raise the handover priority to high."""


def is_frustrated(text: str) -> bool:
    """Whether the message carries frustration signals for priority."""
    lowered = text.casefold()
    return any(marker in lowered for marker in FRUSTRATION_MARKERS)


async def handle_handover(
    connection: AsyncConnection,
    *,
    tenant_code: str,
    phone_e164: str,
    language: Language,
    reason: str,
    text: str,
    event_db_id: int,
    policy_version_id: int | None,
    reply_template: str = "handover-confirm",
) -> HandlerOutcome:
    """Create or acknowledge the handover record and reply in language."""
    repository = HandoverRepository(connection)
    audit = AuditRepository(connection)
    existing = await repository.find_open(tenant_code, phone_e164)
    with observe_span(
        SpanName.HANDLER_HANDOVER,
        {"tenant": tenant_code, "reason": reason},
    ):
        if existing is not None:
            record = existing
            await audit.record(
                actor_type="rule",
                actor_id="handover_handler",
                action="handover_duplicate_acknowledged",
                tenant_code=tenant_code,
                event_id=event_db_id,
                payload={"handover_id": record.id, "reason": reason},
            )
        else:
            priority = "high" if is_frustrated(text) else "normal"
            record = await repository.create(
                tenant_code=tenant_code,
                phone_e164=phone_e164,
                reason=reason,
                priority=priority,
                requesting_event_id=event_db_id,
            )
            await audit.record(
                actor_type="rule",
                actor_id="handover_handler",
                action="handover_created",
                tenant_code=tenant_code,
                event_id=event_db_id,
                payload={
                    "handover_id": record.id,
                    "reason": reason,
                    "priority": priority,
                    "policy_version_id": policy_version_id,
                },
            )
    reply = render_template(reply_template, language)
    return HandlerOutcome(
        reply=reply,
        intent="handover",
        outcome="handover",
        actions=(
            ActionSummary(
                type="handover",
                action_id=f"hov_{record.id}",
                status=record.state,
                reason=reason,
            ),
        ),
        resolved_facts_text="handover requested; support team will follow up",
    )
