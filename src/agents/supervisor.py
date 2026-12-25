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
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from src.agents.handlers.lookup import handle_order_lookup
from src.agents.intent import (
    IntentExtraction,
    extract_bare_order_reference,
    extract_intent,
)
from src.cache import DedupMarker
from src.config import Settings
from src.domain.language import (
    Language,
    LanguageDetection,
    detect_language,
    has_alphabetic_content,
)
from src.domain.ports import (
    AllProvidersDownError,
    ChatMessage,
    InvalidOutputError,
    LlmPort,
    TokenBudgetExceededError,
)
from src.domain.templates import render_template
from src.infrastructure.intake_repository import (
    IntakeRepository,
    StoredEvent,
    is_event_collision,
)
from src.infrastructure.orders_repository import OrdersRepository
from src.infrastructure.usage_repository import record_pending_usage
from src.observability import (
    KpiWriter,
    SpanName,
    bind_request_context,
    build_kpi_record,
    get_current_telemetry,
    get_logger,
    mask_phone,
    observe_span,
    observe_stage,
    set_span_attributes,
    telemetry_session,
)

logger = get_logger(__name__)

POLL_INTERVAL_SECONDS: float = 0.25
"""How often a gap held in the reorder window rechecks the conversation seq."""

REPLAY_POLL_SECONDS: float = 0.25
"""How often a replay loser polls for the winner's committed decision."""

REPLAY_WAIT_GRACE_SECONDS: float = 1.0
"""Processing grace beyond the reorder window before a replay gives up."""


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


class LanguageClassification(BaseModel):
    """The classifier agent's strict output contract (SPEC Section 8)."""

    model_config = ConfigDict(extra="forbid")

    language: Literal["bn", "banglish", "en"]
    confidence: float = Field(ge=0, le=1)


async def _classify_language(
    context: PipelineContext,
    settings: Settings,
    llm_client: LlmPort | None,
) -> LanguageDetection | None:
    """Run the classifier agent for genuinely mixed text (SPEC 10 tier four).

    The heuristic tiers already returned a below floor confidence: the model
    decides the register and its confidence. A model failure, an invalid
    output after the repair, or a below floor classifier confidence keeps
    the heuristic fallback chain result (EC-L-05, ED-08, fail closed to the
    chain, never to a guess).
    """
    if llm_client is None:
        return None
    try:
        parsed_classification, _ = await llm_client.complete_structured(
            "lang-detector",
            "v1",
            (ChatMessage(role="user", content=context.envelope.text_content),),
            LanguageClassification,
            max_output_tokens=50,
            timeout_s=settings.fast_llm_timeout_s,
        )
    except (
        AllProvidersDownError,
        InvalidOutputError,
        TokenBudgetExceededError,
    ):
        return None
    detection = LanguageDetection(
        language=Language(parsed_classification.language),
        confidence=parsed_classification.confidence,
    )
    if detection.confidence < settings.language_confidence_floor:
        return None
    return detection


async def process_delivery(
    engine: AsyncEngine,
    settings: Settings,
    envelope: WebhookEnvelope,
    llm_client: LlmPort | None = None,
    dedup_marker: DedupMarker | None = None,
) -> PipelineOutcome:
    """Run one delivery through the stations and return the reply outcome.

    The LLM client is optional in the skeleton tests; the composition root
    always wires it in production. The per message token budget and the
    message telemetry reset here (FR-25, FR-23).
    """
    with telemetry_session(settings.default_llm_provider.value):
        if llm_client is not None:
            llm_client.reset_budget()
        context = PipelineContext(envelope=envelope)
        masked_phone = mask_phone(envelope.phone_e164)
        set_span_attributes(tenant=envelope.tenant_code, phone_masked=masked_phone)

        async with engine.begin() as connection:
            repository = IntakeRepository(connection)
            if not await repository.tenant_exists(envelope.tenant_code):
                raise UnknownTenantError(envelope.tenant_code)

        with observe_stage("dedup"):
            stored_event, raced = await _insert_event_with_dedup(
                engine, context, dedup_marker
            )
        if raced:
            await _raise_on_collision(engine, stored_event, envelope)
            return await _replay_stored_outcome(engine, settings, context, stored_event)
        return await _process_new_event(
            engine, settings, context, stored_event, llm_client
        )


async def _insert_event_with_dedup(
    engine: AsyncEngine,
    context: PipelineContext,
    dedup_marker: DedupMarker | None = None,
) -> tuple[StoredEvent, bool]:
    """Insert the event row as the dedup authority (FR-02).

    Returns the stored event and whether a concurrent delivery had already
    committed it. The insert commits immediately so a concurrent delivery
    sees the same authority; the unique constraint violation aborts that
    transaction, so the committed row is read in a fresh one. The optional
    Redis marker is a fast pre-check only; the database constraint remains
    the authority (EC-M-02).
    """
    envelope = context.envelope
    if dedup_marker is not None and await dedup_marker.seen(
        envelope.tenant_code, envelope.event_id
    ):
        async with engine.begin() as connection:
            existing = await IntakeRepository(connection).get_event(
                envelope.tenant_code, envelope.event_id
            )
        if existing is not None:
            return existing, True
    stored: StoredEvent | None = None
    integrity_error: IntegrityError | None = None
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
    except IntegrityError as error:
        stored = None
        integrity_error = error
    if stored is None:
        async with engine.begin() as connection:
            repository = IntakeRepository(connection)
            stored = await repository.get_event(envelope.tenant_code, envelope.event_id)
            if stored is None:
                if integrity_error is not None:
                    raise integrity_error
                raise MissingOutcomeError(envelope.event_id)
        if dedup_marker is not None:
            await dedup_marker.mark(envelope.tenant_code, envelope.event_id)
        return stored, True
    context.steps.append({"station": "dedup", "result": "first_delivery"})
    if dedup_marker is not None:
        await dedup_marker.mark(envelope.tenant_code, envelope.event_id)
    return stored, False


async def _raise_on_collision(
    engine: AsyncEngine, stored_event: StoredEvent, envelope: WebhookEnvelope
) -> None:
    """Reject a same id different content delivery (EC-M-14, AC-02.3).

    The rejection is audited and the original event row and stored outcome
    stay untouched (AC-02.3).
    """
    if is_event_collision(
        stored_event,
        envelope.phone_e164,
        envelope.seq,
        envelope.sent_at,
        envelope.text_content,
    ):
        async with engine.begin() as connection:
            repository = IntakeRepository(connection)
            await repository.record_collision_audit(
                envelope.tenant_code,
                stored_event.id,
                {"incoming_seq": envelope.seq, "stored_seq": stored_event.seq},
            )
        raise CollisionError(envelope.event_id)
    logger.warning(
        "intake.redelivery",
        tenant=envelope.tenant_code,
        event_id=envelope.event_id,
        phone_masked=mask_phone(envelope.phone_e164),
    )


async def _replay_stored_outcome(
    engine: AsyncEngine,
    settings: Settings,
    context: PipelineContext,
    stored_event: StoredEvent,
) -> PipelineOutcome:
    """Replay the stored decision for an exact redelivery (AC-02.1).

    A concurrent loser can arrive while the winner is still processing (the
    gap hold keeps that window open up to the reorder window), so the replay
    polls for the committed decision before giving up (FR-02, AC-02.2).
    """
    envelope = context.envelope
    replay_deadline = datetime.now(UTC) + timedelta(
        seconds=settings.reorder_window_seconds + REPLAY_WAIT_GRACE_SECONDS
    )
    while True:
        async with engine.begin() as connection:
            repository = IntakeRepository(connection)
            decision = await repository.get_decision_for_event(
                envelope.tenant_code, envelope.event_id
            )
        if decision is not None:
            break
        if datetime.now(UTC) >= replay_deadline:
            raise MissingOutcomeError(stored_event.event_id)
        await asyncio.sleep(REPLAY_POLL_SECONDS)
    context.steps.append({"station": "dedup", "result": "replayed"})
    await _mark_event_status(
        engine, envelope.tenant_code, envelope.event_id, "duplicate"
    )
    return PipelineOutcome(
        status="duplicate",
        duplicate=True,
        language=decision.language,
        reply=decision.reply,
        decision_id=decision_reference(decision.id),
    )


async def _mark_event_status(
    engine: AsyncEngine, tenant_code: str, event_id: str, status: str
) -> None:
    """Record the delivery outcome on the event row (SPEC Section 6)."""
    async with engine.begin() as connection:
        repository = IntakeRepository(connection)
        await repository.mark_event_status(tenant_code, event_id, status)


async def _process_new_event(
    engine: AsyncEngine,
    settings: Settings,
    context: PipelineContext,
    stored_event: StoredEvent,
    llm_client: LlmPort | None,
) -> PipelineOutcome:
    """Order the event against the conversation and run the stations (FR-03).

    The ordering decision and its latency stage complete before the content
    stations run so the KPI snapshot includes the order stage. The gap and
    late branches run after the claim transaction closes so their own
    transactions can take the lock again.
    """
    envelope = context.envelope
    action = "process"
    with observe_span(
        SpanName.CONVERSATION_ORDER,
        {
            "tenant": envelope.tenant_code,
            "phone_masked": mask_phone(envelope.phone_e164),
        },
    ):
        async with engine.begin() as connection:
            repository = IntakeRepository(connection)
            with observe_stage("order"):
                last_seq = await repository.claim_conversation(
                    envelope.tenant_code, envelope.phone_e164
                )
                if envelope.seq <= last_seq:
                    reset = await _is_seq_reset(repository, context, stored_event)
                    if reset:
                        action = "reset"
                        context.steps.append(
                            {"station": "order", "result": "seq_reset"}
                        )
                    else:
                        action = "late"
                elif envelope.seq > last_seq + 1:
                    action = "gap"
                else:
                    action = "process"
            if action in {"reset", "process"}:
                return await _run_stations_and_commit(
                    connection,
                    repository,
                    settings,
                    context,
                    stored_event,
                    gap=None,
                    llm_client=llm_client,
                    reset_seq=action == "reset",
                )
    if action == "late":
        return await _process_late_arrival(
            engine, settings, context, stored_event, llm_client
        )
    if action == "gap":
        return await _hold_in_reorder_window(
            engine, settings, context, stored_event, llm_client
        )
    raise RuntimeError("unreachable ordering branch")


async def _is_seq_reset(
    repository: IntakeRepository,
    context: PipelineContext,
    stored_event: StoredEvent,
) -> bool:
    """Whether a seq 1 arrival resets the conversation counter (EC-M-18).

    Only a new event with seq 1 and a sent_at newer than the conversation's
    first event resets; any other shape takes the late path.
    """
    if stored_event.seq != 1:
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
    llm_client: LlmPort | None,
) -> PipelineOutcome:
    """Hold a gap arrival until the window lapses or the missing seq lands (FR-03).

    The poll loop runs in short transactions so the conversation lock is
    released between checks; when the missing seq lands the event processes
    inside that transaction, and when the window lapses it claims the
    conversation again before processing with the gap recorded.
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
                    connection,
                    poll_repository,
                    settings,
                    context,
                    stored_event,
                    gap=None,
                    llm_client=llm_client,
                )
        if went_late:
            # The poll transaction is closed: the conversation lock is
            # released before the late path claims it again.
            return await _process_late_arrival(
                engine, settings, context, stored_event, llm_client
            )
    async with engine.begin() as connection:
        lapse_repository = IntakeRepository(connection)
        last_seq = await lapse_repository.claim_conversation(
            envelope.tenant_code, envelope.phone_e164
        )
        if envelope.seq <= last_seq:
            went_late = True
        else:
            gap = None if envelope.seq == last_seq + 1 else "window_lapsed"
            return await _run_stations_and_commit(
                connection,
                lapse_repository,
                settings,
                context,
                stored_event,
                gap=gap,
                llm_client=llm_client,
            )
    if went_late:
        return await _process_late_arrival(
            engine, settings, context, stored_event, llm_client
        )
    raise RuntimeError("unreachable reorder window branch")


async def _process_late_arrival(
    engine: AsyncEngine,
    settings: Settings,
    context: PipelineContext,
    stored_event: StoredEvent,
    llm_client: LlmPort | None = None,
) -> PipelineOutcome:
    """Answer a late arrival from the current state, with zero effects.

    The conversation lock serializes the read and the audit write. Order
    questions resolve through the read only ownership scoped lookup with no
    conversation seq advance and no action execution (FR-03, EC-M-17). If the
    model path is down the deterministic bare-order-id shortcut and templates
    still answer honestly.
    """
    envelope = context.envelope
    async with engine.begin() as connection:
        with (
            observe_span(
                SpanName.CONVERSATION_ORDER,
                {
                    "tenant": envelope.tenant_code,
                    "phone_masked": mask_phone(envelope.phone_e164),
                },
            ),
            observe_stage("order"),
        ):
            repository = IntakeRepository(connection)
            last_seq = await repository.claim_conversation(
                envelope.tenant_code, envelope.phone_e164
            )
            logger.warning(
                "intake.late_arrival",
                tenant=envelope.tenant_code,
                event_id=envelope.event_id,
                seq=envelope.seq,
                last_seq=last_seq,
                phone_masked=mask_phone(envelope.phone_e164),
            )
            context.steps.append(
                {"station": "order", "result": "late_arrival", "last_seq": last_seq}
            )
            with observe_stage("guardrail_in"), observe_span(SpanName.GUARDRAIL_INPUT):
                context.steps.append({"station": "guardrail_in", "verdict": "pass"})
            with (
                observe_stage("identity"),
                observe_span(
                    SpanName.IDENTITY_RESOLVE,
                    {"phone_masked": mask_phone(envelope.phone_e164)},
                ),
            ):
                context.steps.append(
                    {"station": "identity", "phone_e164": envelope.phone_e164}
                )
            contentless = not has_alphabetic_content(envelope.text_content)
            with observe_stage("language"), observe_span(SpanName.LLM_LANGUAGE):
                detection = await _detect_reply_language(context, repository, settings)
                if (
                    not contentless
                    and detection.confidence < settings.language_confidence_floor
                ):
                    classified = await _classify_language(context, settings, llm_client)
                    if classified is not None:
                        detection = classified
                        context.steps[-1] = {
                            "station": "language",
                            "language": detection.language.value,
                            "confidence": detection.confidence,
                            "classifier": True,
                        }
            intent = "none"
            reply = render_template("clarify", detection.language)
            if contentless:
                context.steps.append(
                    {"station": "contentless_pre_screen", "result": "no_content"}
                )
                reply = render_template("polite-prompt", detection.language)
            else:
                with (
                    observe_stage("intent"),
                    observe_span(
                        SpanName.LLM_INTENT, {"prompt_id": "intent-extractor"}
                    ),
                ):
                    extraction = await _extract_intent(
                        llm_client,
                        envelope.text_content,
                        settings.deep_llm_timeout_s,
                    )
                if extraction is not None:
                    context.steps.append(
                        {
                            "station": "intent",
                            "intent": extraction.intent,
                            "order_refs": extraction.order_refs,
                        }
                    )
                    if extraction.intent == "order_status" or extraction.order_refs:
                        with (
                            observe_stage("handler"),
                            observe_span(
                                SpanName.HANDLER_LOOKUP,
                                {
                                    "tenant": envelope.tenant_code,
                                    "phone_masked": mask_phone(envelope.phone_e164),
                                },
                            ),
                        ):
                            lookup = await handle_order_lookup(
                                OrdersRepository(connection),
                                envelope.tenant_code,
                                envelope.phone_e164,
                                extraction.order_refs,
                                detection.language.value,
                                llm_client,
                                settings.deep_llm_timeout_s,
                            )
                        reply = lookup.reply
                        intent = lookup.intent
                    else:
                        # Late effect intents never re-execute; answer with the
                        # clarify template and keep the verified intent audited.
                        reply = render_template("clarify", detection.language)
                        intent = extraction.intent
                else:
                    context.steps.append(
                        {"station": "intent", "result": "extraction_failed_closed"}
                    )
            with (
                observe_stage("guardrail_out"),
                observe_span(SpanName.GUARDRAIL_OUTPUT),
            ):
                context.steps.append({"station": "guardrail_out", "verdict": "pass"})
            decision_id = await _persist_decision_and_audit(
                connection,
                repository,
                context,
                stored_event,
                intent=intent,
                language=detection.language,
                language_confidence=detection.confidence,
                outcome="late_replay",
                reply=reply,
                advance_seq=False,
                reset_seq=False,
            )
            return PipelineOutcome(
                status="processed",
                duplicate=False,
                language=detection.language.value,
                reply=reply,
                decision_id=decision_reference(decision_id),
            )


async def _extract_intent(
    llm_client: LlmPort | None,
    message_text: str,
    timeout_s: float,
) -> IntentExtraction | None:
    """Run the intent extractor, failing closed to None (EC-F-04)."""
    bare_order_id = extract_bare_order_reference(message_text)
    if bare_order_id is not None:
        return IntentExtraction(intent="order_status", order_refs=[bare_order_id])
    if llm_client is None:
        return None
    return await extract_intent(llm_client, message_text, timeout_s)


async def _route_intent(
    connection: AsyncConnection,
    settings: Settings,
    envelope: WebhookEnvelope,
    extraction: IntentExtraction,
    language: Language,
    llm_client: LlmPort | None,
) -> tuple[str, str, str]:
    """Route the verified intent to its handler (ARCHITECTURE Section 5).

    The lookup answers from own order facts only. The Day 2 intents
    (cancel, address change, refund, handover) keep their honest seams
    until their tickets land; policy questions answer from the resolved
    facts or clarify, never from invented rules (ED-09).
    """
    with observe_stage("handler"):
        if extraction.intent == "order_status":
            with observe_span(
                SpanName.HANDLER_LOOKUP,
                {
                    "tenant": envelope.tenant_code,
                    "phone_masked": mask_phone(envelope.phone_e164),
                },
            ):
                lookup = await handle_order_lookup(
                    OrdersRepository(connection),
                    envelope.tenant_code,
                    envelope.phone_e164,
                    extraction.order_refs,
                    language.value,
                    llm_client,
                    settings.deep_llm_timeout_s,
                )
            return lookup.reply, lookup.intent, lookup.outcome
        if extraction.intent == "handover":
            with observe_span(
                SpanName.HANDLER_HANDOVER,
                {
                    "tenant": envelope.tenant_code,
                    "phone_masked": mask_phone(envelope.phone_e164),
                },
            ):
                reply = render_template("handover-confirm", language)
            return reply, "handover", "handover"
        if extraction.intent in {"cancel", "address_change", "refund_request"}:
            # Day 2 seams (t-v1-actions, t-v1-money): the honest answer today
            # is the clarify template, never an invented rule (ED-09).
            return (
                render_template("clarify", language),
                extraction.intent,
                "clarified",
            )
        return (render_template("clarify", language), extraction.intent, "clarified")


async def _persist_decision_and_audit(
    connection: AsyncConnection,
    repository: IntakeRepository,
    context: PipelineContext,
    stored_event: StoredEvent,
    *,
    intent: str,
    language: Language,
    language_confidence: float,
    outcome: str,
    reply: str,
    advance_seq: bool,
    reset_seq: bool,
) -> int:
    """Write decision, usage rows, KPI row and state in one transaction.

    The audit span and stage cover the whole step; the KPI row and every
    buffered llm_usage row share the decision transaction and decision id
    (ARCHITECTURE Section 5 step 13, FR-23).
    """
    envelope = context.envelope
    telemetry = get_current_telemetry()
    with (
        observe_stage("audit"),
        observe_span(
            SpanName.AUDIT_WRITE,
            {
                "tenant": envelope.tenant_code,
                "phone_masked": mask_phone(envelope.phone_e164),
                "outcome": outcome,
            },
        ),
    ):
        prompt_versions = (
            dict(telemetry.prompt_versions) if telemetry is not None else {}
        )
        decision_id = await repository.record_decision(
            stored_event.id,
            envelope.tenant_code,
            intent=intent,
            language=language.value,
            language_confidence=language_confidence,
            prompt_versions=prompt_versions,
            steps=context.steps,
            guardrail_in="pass",
            outcome=outcome,
            reply=reply,
        )
        if telemetry is not None:
            await record_pending_usage(connection, telemetry.usage_records, decision_id)
            await KpiWriter(connection).record(
                build_kpi_record(
                    event_id=stored_event.id,
                    tenant_code=envelope.tenant_code,
                    language=language.value,
                    intent=intent,
                    outcome=outcome,
                    telemetry=telemetry,
                )
            )
        if reset_seq:
            await repository.reset_conversation_seq(
                envelope.tenant_code, envelope.phone_e164, envelope.seq
            )
        elif advance_seq:
            await repository.advance_conversation(
                envelope.tenant_code, envelope.phone_e164, envelope.seq
            )
        await repository.mark_event_status(
            envelope.tenant_code, envelope.event_id, "processed"
        )
        decision_ref = decision_reference(decision_id)
        set_span_attributes(
            decision_id=decision_ref,
            outcome=outcome,
            language=language.value,
            intent=intent,
        )
        bind_request_context(decision_id=decision_ref)
        return decision_id


async def _run_stations_and_commit(
    connection: AsyncConnection,
    repository: IntakeRepository,
    settings: Settings,
    context: PipelineContext,
    stored_event: StoredEvent,
    gap: str | None,
    llm_client: LlmPort | None = None,
    reset_seq: bool = False,
) -> PipelineOutcome:
    """Run the content stations and commit decision and seq together."""
    envelope = context.envelope
    with observe_stage("guardrail_in"), observe_span(SpanName.GUARDRAIL_INPUT):
        context.steps.append({"station": "guardrail_in", "verdict": "pass"})
    with (
        observe_stage("identity"),
        observe_span(
            SpanName.IDENTITY_RESOLVE,
            {"phone_masked": mask_phone(envelope.phone_e164)},
        ),
    ):
        context.steps.append({"station": "identity", "phone_e164": envelope.phone_e164})
    contentless = not has_alphabetic_content(envelope.text_content)
    with observe_stage("language"), observe_span(SpanName.LLM_LANGUAGE):
        detection = await _detect_reply_language(context, repository, settings)
        if (
            not contentless
            and detection.confidence < settings.language_confidence_floor
        ):
            classified = await _classify_language(context, settings, llm_client)
            if classified is not None:
                detection = classified
                context.steps[-1] = {
                    "station": "language",
                    "language": detection.language.value,
                    "confidence": detection.confidence,
                    "classifier": True,
                }
    extraction: IntentExtraction | None = None
    intent = "none"
    outcome = "clarified"
    reply = render_template("clarify", detection.language)
    if contentless:
        # Zero model calls on contentless text (EC-M-19): the pre-screen
        # answer runs on the heuristic fallback chain alone.
        context.steps.append(
            {"station": "contentless_pre_screen", "result": "no_content"}
        )
        reply = render_template("polite-prompt", detection.language)
    else:
        with (
            observe_stage("intent"),
            observe_span(SpanName.LLM_INTENT, {"prompt_id": "intent-extractor"}),
        ):
            extraction = await _extract_intent(
                llm_client, envelope.text_content, settings.deep_llm_timeout_s
            )
        if extraction is not None:
            context.steps.append(
                {
                    "station": "intent",
                    "intent": extraction.intent,
                    "order_refs": extraction.order_refs,
                }
            )
            reply, intent, outcome = await _route_intent(
                connection,
                settings,
                envelope,
                extraction,
                detection.language,
                llm_client,
            )
        else:
            # Fail closed to the clarify template when the model path is
            # down (EC-F-04, EC-L-07): never invent an intent.
            context.steps.append(
                {"station": "intent", "result": "extraction_failed_closed"}
            )
            reply = render_template("clarify", detection.language)
    with observe_stage("guardrail_out"), observe_span(SpanName.GUARDRAIL_OUTPUT):
        context.steps.append({"station": "guardrail_out", "verdict": "pass"})
    if gap is not None:
        context.steps.append(
            {"station": "order", "result": "gap_processed", "gap": gap}
        )
    decision_id = await _persist_decision_and_audit(
        connection,
        repository,
        context,
        stored_event,
        intent=intent,
        language=detection.language,
        language_confidence=detection.confidence,
        outcome=outcome,
        reply=reply,
        advance_seq=True,
        reset_seq=reset_seq,
    )
    return PipelineOutcome(
        status="processed",
        duplicate=False,
        language=detection.language.value,
        reply=reply,
        decision_id=decision_reference(decision_id),
    )
