"""The deterministic supervisor pipeline skeleton (ED-01, ARCHITECTURE Section 5).

Stations run in fixed order: validate, dedup, order, guardrail in, identity,
contentless pre-screen, language, intent, handler, output guardrail, compose,
audit. The supervisor validates structure and verifies claims, it never
interprets meaning (PRD Section 12). Day 2 stations (intent extraction,
handlers, output guardrail, money) land behind the same pipeline shape.

Transaction ownership (FR-02, FR-03): the event insert commits first as the
dedup authority, an exact redelivery replays the committed decision in a read
only transaction, and a new event processes inside one transaction that holds
the conversation claim, writes the decision and advances the seq together. A
gap arrival polls the conversation in short read transactions until the
missing seq lands or the reorder window lapses, then processes with the gap
recorded in the decision steps.
"""

import asyncio
import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine

from src.config import Settings
from src.domain.language import (
    Language,
    LanguageDetection,
    detect_language,
    has_alphabetic_content,
)
from src.domain.templates import render_template
from src.infrastructure.intake_repository import (
    IntakeRepository,
    StoredEvent,
    is_event_collision,
)

logger = logging.getLogger(__name__)

POLL_INTERVAL_SECONDS: float = 0.25
"""How often a gap held in the reorder window rechecks the conversation seq."""


@dataclass(frozen=True)
class WebhookEnvelope:
    """One validated webhook event, normalized for the pipeline (SPEC 4.1)."""

    event_id: str
    tenant_code: str
    phone_e164: str
    seq: int
    sent_at: datetime
    text_content: str


@dataclass(frozen=True)
class PipelineOutcome:
    """The reply side of one processed delivery (SPEC 4.1 response shape)."""

    status: str
    duplicate: bool
    language: str
    reply: str
    decision_id: str | None
    policy_version_id: int | None = None


@dataclass
class PipelineContext:
    """Per delivery state carried across the stations."""

    envelope: WebhookEnvelope
    steps: list[dict[str, object]] = field(
        default_factory=lambda: list[dict[str, object]]()
    )
    detection: LanguageDetection | None = None


def decision_reference(decision_id: int) -> str:
    """Return the public decision id shape (dec_ prefix, SPEC 4.1)."""
    return f"dec_{decision_id}"


class UnknownTenantError(Exception):
    """The envelope names a tenant that does not exist (intake rejection)."""


class CollisionError(Exception):
    """Same event id delivered with different content (EC-M-14, 400)."""


class MissingOutcomeError(Exception):
    """A stored event has no committed decision to replay (integrity defect)."""


async def _detect_reply_language(
    context: PipelineContext,
    repository: IntakeRepository,
    settings: Settings,
) -> LanguageDetection:
    """Run the language tiers with the conversation fallback chain (ED-08)."""
    last_language_raw = await repository.get_last_confident_language(
        context.envelope.tenant_code,
        context.envelope.phone_e164,
        settings.language_confidence_floor,
    )
    conversation_last = (
        None if last_language_raw is None else Language(last_language_raw)
    )
    detection = detect_language(
        context.envelope.text_content,
        settings.effective_banglish_lexicon,
        conversation_last_language=conversation_last,
        confidence_floor=settings.language_confidence_floor,
    )
    context.detection = detection
    context.steps.append(
        {
            "station": "language",
            "language": detection.language.value,
            "confidence": detection.confidence,
        }
    )
    return detection


async def process_delivery(
    engine: AsyncEngine,
    settings: Settings,
    envelope: WebhookEnvelope,
) -> PipelineOutcome:
    """Run one delivery through the stations and return the reply outcome."""
    context = PipelineContext(envelope=envelope)

    async with engine.begin() as connection:
        repository = IntakeRepository(connection)
        if not await repository.tenant_exists(envelope.tenant_code):
            raise UnknownTenantError(envelope.tenant_code)

    stored_event, raced = await _insert_event_with_dedup(engine, context)
    if raced:
        await _raise_on_collision(stored_event, envelope)
        return await _replay_stored_outcome(engine, context, stored_event)
    return await _process_new_event(engine, settings, context, stored_event)


async def _insert_event_with_dedup(
    engine: AsyncEngine, context: PipelineContext
) -> tuple[StoredEvent, bool]:
    """Insert the event row as the dedup authority (FR-02).

    Returns the stored event and whether a concurrent delivery had already
    committed it. The insert commits immediately so a concurrent delivery
    sees the same authority; the unique constraint violation aborts that
    transaction, so the committed row is read in a fresh one.
    """
    envelope = context.envelope
    stored: StoredEvent | None = None
    try:
        async with engine.begin() as connection:
            repository = IntakeRepository(connection)
            await repository.insert_event(
                envelope.tenant_code,
                envelope.event_id,
                envelope.phone_e164,
                envelope.seq,
                envelope.sent_at,
                envelope.text_content,
            )
            stored = await repository.get_event(envelope.tenant_code, envelope.event_id)
    except IntegrityError:
        stored = None
    if stored is None:
        async with engine.begin() as connection:
            repository = IntakeRepository(connection)
            stored = await repository.get_event(envelope.tenant_code, envelope.event_id)
        if stored is None:
            raise
        return stored, True
    context.steps.append({"station": "dedup", "result": "first_delivery"})
    return stored, False


async def _raise_on_collision(
    stored_event: StoredEvent, envelope: WebhookEnvelope
) -> None:
    """Reject a same id different content delivery (EC-M-14)."""
    if is_event_collision(
        stored_event,
        envelope.phone_e164,
        envelope.seq,
        envelope.sent_at,
        envelope.text_content,
    ):
        raise CollisionError(envelope.event_id)
    logger.warning(
        "intake.redelivery",
        extra={
            "tenant": envelope.tenant_code,
            "event_id": envelope.event_id,
        },
    )


async def _replay_stored_outcome(
    engine: AsyncEngine,
    context: PipelineContext,
    stored_event: StoredEvent,
) -> PipelineOutcome:
    """Replay the stored decision for an exact redelivery (AC-02.1)."""
    async with engine.begin() as connection:
        repository = IntakeRepository(connection)
        decision = await repository.get_decision_for_event(stored_event.id)
    if decision is None:
        raise MissingOutcomeError(stored_event.event_id)
    context.steps.append({"station": "dedup", "result": "replayed"})
    return PipelineOutcome(
        status="duplicate",
        duplicate=True,
        language=decision.language,
        reply=decision.reply,
        decision_id=decision_reference(decision.id),
    )


async def _process_new_event(
    engine: AsyncEngine,
    settings: Settings,
    context: PipelineContext,
    stored_event: StoredEvent,
) -> PipelineOutcome:
    """Order the event against the conversation and run the stations (FR-03).

    The ordering decision happens under the conversation claim, but the gap
    and late branches run after the claim transaction closes so their own
    transactions can take the lock again.
    """
    envelope = context.envelope
    went_late = False
    went_gap = False
    async with engine.begin() as connection:
        repository = IntakeRepository(connection)
        last_seq = await repository.claim_conversation(
            envelope.tenant_code, envelope.phone_e164
        )
        if envelope.seq <= last_seq:
            reset = await _is_seq_reset(repository, context, stored_event, last_seq)
            if reset:
                context.steps.append({"station": "order", "result": "seq_reset"})
                return await _run_stations_and_commit(
                    repository, settings, context, stored_event, gap=None
                )
            went_late = True
        elif envelope.seq > last_seq + 1:
            went_gap = True
        else:
            return await _run_stations_and_commit(
                repository, settings, context, stored_event, gap=None
            )
    if went_late:
        # The claim transaction is closed: the late path re-claims freely.
        return await _process_late_arrival(engine, settings, context, stored_event)
    if went_gap:
        # The claim transaction is closed: the held lock no longer blocks
        # the poll loop (this was a live deadlock before the fix).
        return await _hold_in_reorder_window(engine, settings, context, stored_event)
    raise RuntimeError("unreachable ordering branch")


async def _is_seq_reset(
    repository: IntakeRepository,
    context: PipelineContext,
    stored_event: StoredEvent,
    last_seq: int,
) -> bool:
    """Whether a seq 1 arrival resets the conversation counter (EC-M-18).

    Only a new event with seq 1 and a sent_at newer than the conversation's
    first event resets; any other shape takes the late path.
    """
    if stored_event.seq != 1 or last_seq <= 1:
        return False
    first_sent_at = await repository.get_first_event_sent_at(
        context.envelope.tenant_code, context.envelope.phone_e164
    )
    if first_sent_at is None:
        return False
    return bool(stored_event.sent_at > first_sent_at)


async def _hold_in_reorder_window(
    engine: AsyncEngine,
    settings: Settings,
    context: PipelineContext,
    stored_event: StoredEvent,
) -> PipelineOutcome:
    """Hold a gap arrival until the window lapses or the missing seq lands (FR-03).

    The poll loop runs in short transactions so the conversation lock is
    released between checks; when the missing seq lands the event processes
    inside that transaction, and when the window lapses it processes with the
    gap recorded in the decision steps.
    """
    envelope = context.envelope
    window_ends = datetime.now(UTC) + timedelta(seconds=settings.reorder_window_seconds)
    context.steps.append(
        {
            "station": "order",
            "result": "gap_hold",
            "window_seconds": settings.reorder_window_seconds,
        }
    )
    while datetime.now(UTC) < window_ends:
        await asyncio.sleep(POLL_INTERVAL_SECONDS)
        went_late = False
        async with engine.begin() as connection:
            poll_repository = IntakeRepository(connection)
            last_seq = await poll_repository.claim_conversation(
                envelope.tenant_code, envelope.phone_e164
            )
            if envelope.seq <= last_seq:
                went_late = True
            elif envelope.seq == last_seq + 1:
                return await _run_stations_and_commit(
                    poll_repository,
                    settings,
                    context,
                    stored_event,
                    gap=None,
                )
        if went_late:
            # The poll transaction is closed: the conversation lock is
            # released before the late path claims it again.
            return await _process_late_arrival(engine, settings, context, stored_event)
    async with engine.begin() as connection:
        lapse_repository = IntakeRepository(connection)
        return await _run_stations_and_commit(
            lapse_repository,
            settings,
            context,
            stored_event,
            gap="window_lapsed",
        )


async def _process_late_arrival(
    engine: AsyncEngine,
    settings: Settings,
    context: PipelineContext,
    stored_event: StoredEvent,
) -> PipelineOutcome:
    """Answer a late arrival from the current state, no effects (FR-03, EC-M-17)."""
    envelope = context.envelope
    async with engine.begin() as connection:
        repository = IntakeRepository(connection)
        last_seq = await repository.claim_conversation(
            envelope.tenant_code, envelope.phone_e164
        )
        context.steps.append(
            {"station": "order", "result": "late_arrival", "last_seq": last_seq}
        )
        detection = await _detect_reply_language(context, repository, settings)
        reply = render_template("polite-prompt", detection.language)
        decision_id = await repository.record_decision(
            stored_event.id,
            envelope.tenant_code,
            intent="none",
            language=detection.language.value,
            language_confidence=detection.confidence,
            prompt_versions={},
            steps=context.steps,
            guardrail_in="pass",
            outcome="late_replay",
            reply=reply,
        )
        return PipelineOutcome(
            status="processed",
            duplicate=False,
            language=detection.language.value,
            reply=reply,
            decision_id=decision_reference(decision_id),
        )


async def _run_stations_and_commit(
    repository: IntakeRepository,
    settings: Settings,
    context: PipelineContext,
    stored_event: StoredEvent,
    gap: str | None,
) -> PipelineOutcome:
    """Run the content stations and commit decision and seq together."""
    envelope = context.envelope
    context.steps.append({"station": "guardrail_in", "verdict": "pass"})
    context.steps.append({"station": "identity", "phone_e164": envelope.phone_e164})
    detection = await _detect_reply_language(context, repository, settings)
    contentless = not has_alphabetic_content(envelope.text_content)
    if contentless:
        context.steps.append(
            {"station": "contentless_pre_screen", "result": "no_content"}
        )
        reply = render_template("polite-prompt", detection.language)
    else:
        context.steps.append({"station": "intent", "result": "extraction_not_wired"})
        reply = render_template("clarify", detection.language)
    if gap is not None:
        context.steps.append(
            {"station": "order", "result": "gap_processed", "gap": gap}
        )
    decision_id = await repository.record_decision(
        stored_event.id,
        envelope.tenant_code,
        intent="none",
        language=detection.language.value,
        language_confidence=detection.confidence,
        prompt_versions={},
        steps=context.steps,
        guardrail_in="pass",
        outcome="clarified",
        reply=reply,
    )
    await repository.advance_conversation(
        envelope.tenant_code, envelope.phone_e164, envelope.seq
    )
    return PipelineOutcome(
        status="processed",
        duplicate=False,
        language=detection.language.value,
        reply=reply,
        decision_id=decision_reference(decision_id),
    )
