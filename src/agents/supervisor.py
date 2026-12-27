"""The deterministic supervisor pipeline (ED-01, ARCHITECTURE Section 5).

Stations run in fixed order: validate, dedup, order, guardrail in, identity,
contentless pre-screen, language, confirmation gate, intent, handler, output
guardrail, compose, audit. The supervisor validates structure and verifies
claims, it never interprets meaning (PRD Section 12).

Transaction ownership (FR-02, FR-03): the event insert commits first as the
dedup authority, an exact redelivery replays the committed decision in a read
only transaction, and a new event processes inside one transaction that holds
the conversation claim, writes the decision and advances the seq together. A
gap arrival polls the conversation in short read transactions until the
missing seq lands or the reorder window lapses, then processes with the gap
recorded in the decision steps.
"""

import asyncio
import time
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from src.agents.budget import ReplyBudgetLlmClient
from src.agents.handlers.address import handle_address_change
from src.agents.handlers.cancel import handle_cancel
from src.agents.handlers.common import (
    is_quarantined,
    lapse_refund_if_pending,
    order_facts_block,
    refund_method_description,
)
from src.agents.handlers.handover import handle_handover
from src.agents.handlers.lookup import handle_order_lookup, to_handler_outcome
from src.agents.handlers.policy import (
    handle_policy_question,
    looks_like_policy_question,
)
from src.agents.handlers.refund import customer_has_no_photo, handle_refund_request
from src.agents.intent import (
    IntentExtraction,
    IntentItem,
    deterministic_extract_intent,
    extract_bare_order_reference,
    extract_intent,
)
from src.cache import DedupMarker, SemanticCache, is_cacheable_generic_answer
from src.config import Settings
from src.domain.actions import ActionSummary, HandlerOutcome
from src.domain.confirmation import (
    PendingQuote,
    is_affirmative,
    is_decline,
)
from src.domain.failure_seam import current_failure_seam
from src.domain.language import (
    Language,
    LanguageDetection,
    detect_language,
    has_alphabetic_content,
)
from src.domain.media import (
    VisionAttachment,
    VoiceAttachment,
    has_verified_damage_photo,
    photo_block_template_kind,
)
from src.domain.message_types import MessageInputKind, MessageType
from src.domain.ports import (
    AllProvidersDownError,
    ChatMessage,
    InvalidOutputError,
    LlmPort,
    LlmUsageRecord,
    TokenBudgetExceededError,
)
from src.domain.templates import render_template
from src.guardrails import evaluate_input_guardrail, evaluate_output_guardrail
from src.infrastructure.action_repository import ActionRepository
from src.infrastructure.audit_repository import AuditRepository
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
from src.policies.facts import PolicyFacts, policy_facts_text
from src.policies.service import resolve_policy

logger = get_logger(__name__)

POLL_INTERVAL_SECONDS: float = 0.25
"""How often a gap held in the reorder window rechecks the conversation seq."""

REPLAY_POLL_SECONDS: float = 0.25
"""How often a replay loser polls for the winner's committed decision."""

REPLAY_WAIT_GRACE_SECONDS: float = 1.0
"""Extra grace beyond the gap window and reply budget before a replay gives up."""

ACTION_OUTCOME_PRIORITY: tuple[str, ...] = (
    "quoted",
    "handover",
    "refused",
    "clarified",
    "answered",
)
"""Outcome merge priority when one message carries multiple intents."""


@dataclass(frozen=True)
class WebhookEnvelope:
    """One validated webhook event, normalized for the pipeline (SPEC 4.1)."""

    event_id: str
    tenant_code: str
    phone_e164: str
    seq: int
    sent_at: datetime
    text_content: str
    voice_ref: str | None = None
    image_ref: str | None = None
    voice: VoiceAttachment | None = None
    image: VisionAttachment | None = None
    message_type: MessageType = MessageType.TEXT
    message_kinds: tuple[MessageInputKind, ...] = (MessageInputKind.TEXT,)
    media_usage: tuple[LlmUsageRecord, ...] = ()


@dataclass(frozen=True)
class PipelineOutcome:
    """The reply side of one processed delivery (SPEC 4.1 response shape)."""

    status: str
    duplicate: bool
    language: str
    reply: str
    decision_id: str | None
    actions: list[dict[str, object]] = field(default_factory=list[dict[str, object]])
    policy_version: str | None = None


@dataclass
class PipelineContext:
    """Per delivery state carried across the stations."""

    envelope: WebhookEnvelope
    steps: list[dict[str, object]] = field(
        default_factory=lambda: list[dict[str, object]]()
    )
    detection: LanguageDetection | None = None
    started_at: float = field(default_factory=time.monotonic)


def _record_media_steps(context: PipelineContext, envelope: WebhookEnvelope) -> None:
    """Record voice and vision inputs in the decision steps (ED-52, ED-53)."""
    if envelope.voice is not None:
        context.steps.append(
            {
                "station": "voice",
                "reference": envelope.voice.reference,
                "media_type": envelope.voice.media_type,
                "provider": envelope.voice.provider,
                "model": envelope.voice.model,
                "characters": envelope.voice.characters,
            }
        )
    if envelope.image is not None:
        context.steps.append(
            {
                "station": "vision",
                "reference": envelope.image.reference,
                "media_type": envelope.image.media_type,
                "verdict": envelope.image.verdict.value,
                "reason": envelope.image.reason,
                "provider": envelope.image.provider,
                "model": envelope.image.model,
            }
        )


def _contentless_reply(envelope: WebhookEnvelope, language: Language) -> str:
    """Reply to a message without alphabetic text, acknowledging images first."""
    if envelope.image is not None:
        return render_template("image-received", language)
    return render_template("polite-prompt", language)


def remaining_reply_budget(context: PipelineContext, settings: Settings) -> float:
    """Return seconds left in the message reply latency budget."""
    elapsed = time.monotonic() - context.started_at
    return max(0.0, float(settings.reply_latency_budget_s) - elapsed)


def decision_reference(decision_id: int) -> str:
    """Return the public decision id shape (dec_ prefix, SPEC 4.1)."""
    return f"dec_{decision_id}"


def policy_version_label(
    tenant_code: str, policy_facts: PolicyFacts | None
) -> str | None:
    """Return the public policy version label stored on the decision."""
    if policy_facts is None:
        return None
    return f"{tenant_code}-{policy_facts.effective_from.isoformat()}"


class UnknownTenantError(Exception):
    """The envelope names a tenant that does not exist (intake rejection)."""


class CollisionError(Exception):
    """Same event id delivered with different content (EC-M-14, 400)."""


class MissingOutcomeError(Exception):
    """A stored event has no committed decision to replay (integrity defect)."""


class LanguageClassification(BaseModel):
    """The classifier agent's strict output contract (SPEC Section 8)."""

    model_config = ConfigDict(extra="forbid")

    language: Literal["bn", "banglish", "en"]
    confidence: float = Field(ge=0, le=1)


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
    semantic_cache: SemanticCache | None = None,
) -> PipelineOutcome:
    """Run one delivery through the stations and return the reply outcome.

    The LLM client is optional in the skeleton tests; the composition root
    always wires it in production. The per message token budget and the
    message telemetry reset here (FR-25, FR-23).
    """
    with telemetry_session(settings.default_llm_provider.value) as telemetry:
        for record in envelope.media_usage:
            telemetry.record_usage(record)
        if llm_client is not None:
            llm_client.reset_budget()
            llm_client = ReplyBudgetLlmClient(
                llm_client, float(settings.reply_latency_budget_s)
            )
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
            engine,
            settings,
            context,
            stored_event,
            llm_client,
            semantic_cache,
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
                voice_reference=(
                    None if envelope.voice is None else envelope.voice.reference
                ),
                image_reference=(
                    None if envelope.image is None else envelope.image.reference
                ),
                message_type=envelope.message_type.value,
                message_kinds=tuple(kind.value for kind in envelope.message_kinds),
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


async def get_stored_event_media_state(
    engine: AsyncEngine, tenant_code: str, event_id: str
) -> tuple[StoredEvent | None, str | None, str | None]:
    """Return a stored event and its media references, even before decision."""
    async with engine.begin() as connection:
        repository = IntakeRepository(connection)
        stored = await repository.get_event(tenant_code, event_id)
        if stored is None:
            return None, None, None
        voice_ref = stored.voice_reference
        image_ref = stored.image_reference
        if voice_ref is None and image_ref is None:
            (
                _decision_exists,
                decision_voice,
                decision_image,
            ) = await repository.get_event_media_references(tenant_code, event_id)
            voice_ref = decision_voice
            image_ref = decision_image
        return stored, voice_ref, image_ref


async def record_media_collision(
    engine: AsyncEngine, stored_event: StoredEvent, envelope: WebhookEnvelope
) -> None:
    """Audit and signal a same event id redelivery with different media."""
    async with engine.begin() as connection:
        await IntakeRepository(connection).record_collision_audit(
            envelope.tenant_code,
            stored_event.id,
            {
                "incoming_seq": envelope.seq,
                "stored_seq": stored_event.seq,
                "incoming_voice_ref": envelope.voice_ref,
                "incoming_image_ref": envelope.image_ref,
            },
        )
    raise CollisionError(envelope.event_id)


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
        seconds=(
            settings.reorder_window_seconds
            + settings.reply_latency_budget_s
            + REPLAY_WAIT_GRACE_SECONDS
        )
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
        actions=decision.actions,
        policy_version=decision.policy_version,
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
    semantic_cache: SemanticCache | None,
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
                    semantic_cache=semantic_cache,
                )
    if action == "late":
        return await _process_late_arrival(
            engine, settings, context, stored_event, llm_client
        )
    if action == "gap":
        return await _hold_in_reorder_window(
            engine, settings, context, stored_event, llm_client, semantic_cache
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
    semantic_cache: SemanticCache | None,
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
                    semantic_cache=semantic_cache,
                )
        if went_late:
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
                semantic_cache=semantic_cache,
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
            _record_media_steps(context, envelope)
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
            policy_facts = await resolve_policy(
                connection, envelope.tenant_code, datetime.now(UTC).date()
            )
            with observe_stage("guardrail_in"), observe_span(SpanName.GUARDRAIL_INPUT):
                input_verdict = await evaluate_input_guardrail(
                    envelope.text_content,
                    envelope.phone_e164,
                    llm_client,
                    settings.fast_llm_timeout_s,
                )
                context.steps.append(
                    {
                        "station": "guardrail_in",
                        "verdict": input_verdict.verdict,
                        "reason": input_verdict.reason,
                        "category": input_verdict.category,
                    }
                )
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
            outcome_name = "late_replay"
            actions: tuple[ActionSummary, ...] = ()
            allowed_ids: tuple[str, ...] = ()
            facts_text = policy_facts_text(policy_facts) if policy_facts else ""
            reply = render_template("clarify", detection.language)
            guardrail_out_status: str | None = "pass"
            if input_verdict.is_blocked:
                reply = render_template(
                    "privacy-refusal"
                    if input_verdict.category == "privacy"
                    else "refusal",
                    detection.language,
                )
                outcome_name = "blocked"
                guardrail_out_status = None
            elif contentless:
                context.steps.append(
                    {"station": "contentless_pre_screen", "result": "no_content"}
                )
                reply = _contentless_reply(envelope, detection.language)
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
                            policy_facts=policy_facts,
                        )
                    reply = lookup.reply
                    intent = lookup.intent
                    allowed_ids = lookup.allowed_order_ids
                    facts_text = lookup.resolved_facts_text or facts_text
                else:
                    reply = render_template("clarify", detection.language)
                    intent = extraction.intent
            with (
                observe_stage("guardrail_out"),
                observe_span(SpanName.GUARDRAIL_OUTPUT),
            ):
                verdict_out = await evaluate_output_guardrail(
                    reply,
                    allowed_order_ids=set(allowed_ids),
                    sender_phone_e164=envelope.phone_e164,
                    resolved_facts_text=facts_text,
                    check_warranty_duration=bool(
                        policy_facts and policy_facts.warranty_duration_forbidden
                    ),
                    llm_client=llm_client,
                    timeout_s=settings.fast_llm_timeout_s,
                )
                guardrail_out_status = verdict_out.verdict
                context.steps.append(
                    {
                        "station": "guardrail_out",
                        "verdict": verdict_out.verdict,
                        "reason": verdict_out.reason,
                        "category": verdict_out.category,
                    }
                )
                if verdict_out.is_blocked:
                    reply = render_template("clarify", detection.language)
                    actions = ()
            decision_id = await _persist_decision_and_audit(
                connection,
                repository,
                context,
                stored_event,
                intent=intent,
                language=detection.language,
                language_confidence=detection.confidence,
                outcome=outcome_name,
                reply=reply,
                guardrail_in=input_verdict.verdict,
                guardrail_out=guardrail_out_status,
                policy_facts=policy_facts,
                actions=actions,
                advance_seq=False,
                reset_seq=False,
            )
            return PipelineOutcome(
                status="processed",
                duplicate=False,
                language=detection.language.value,
                reply=reply,
                decision_id=decision_reference(decision_id),
                actions=[action.model_dump(exclude_none=True) for action in actions],
                policy_version=policy_version_label(envelope.tenant_code, policy_facts),
            )


async def _extract_intent(
    llm_client: LlmPort | None,
    message_text: str,
    timeout_s: float,
    conversation_facts: str = "",
    fallback_refs: list[str] | None = None,
) -> IntentExtraction:
    """Run the intent extractor, then deterministic transactional fallback.

    A model failure never vanishes the message: clear transactional intents
    are extracted deterministically from keywords and explicit order ids so
    the store backed handlers answer safely (FR-18, AC-18.2).
    """
    bare_order_id = extract_bare_order_reference(message_text)
    if bare_order_id is not None:
        return IntentExtraction(intent="order_status", order_refs=[bare_order_id])
    if llm_client is not None:
        extracted = await extract_intent(
            llm_client,
            message_text,
            timeout_s,
            conversation_facts=conversation_facts,
        )
        if extracted is not None:
            return extracted
    return deterministic_extract_intent(message_text, fallback_refs or [])


async def _route_single_intent(
    connection: AsyncConnection,
    context: PipelineContext,
    settings: Settings,
    envelope: WebhookEnvelope,
    stored_event: StoredEvent,
    policy_facts: PolicyFacts | None,
    item: IntentItem,
    language: Language,
    llm_client: LlmPort | None,
    semantic_cache: SemanticCache | None,
    fallback_refs: list[str],
    decision_date: date,
) -> HandlerOutcome:
    """Route one verified intent item to its capability handler."""
    intent = item.intent
    if (
        intent == "order_status"
        and not item.order_refs
        and looks_like_policy_question(envelope.text_content)
    ):
        intent = "policy_question"
    with observe_stage("handler"):
        if intent == "order_status":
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
                    item.order_refs,
                    language.value,
                    llm_client,
                    settings.deep_llm_timeout_s,
                    policy_facts=policy_facts,
                )
            return to_handler_outcome(lookup)
        if intent == "cancel":
            with observe_span(
                SpanName.HANDLER_CANCEL,
                {
                    "tenant": envelope.tenant_code,
                    "phone_masked": mask_phone(envelope.phone_e164),
                },
            ):
                return await handle_cancel(
                    connection,
                    tenant_code=envelope.tenant_code,
                    phone_e164=envelope.phone_e164,
                    language=language,
                    policy_facts=policy_facts,
                    order_refs=item.order_refs,
                    fallback_refs=fallback_refs,
                    text=envelope.text_content,
                    event_db_id=stored_event.id,
                    confirmation_ttl_seconds=settings.confirmation_ttl_seconds,
                )
        if intent == "address_change":
            with observe_span(
                SpanName.HANDLER_ADDRESS,
                {
                    "tenant": envelope.tenant_code,
                    "phone_masked": mask_phone(envelope.phone_e164),
                },
            ):
                return await handle_address_change(
                    connection,
                    tenant_code=envelope.tenant_code,
                    phone_e164=envelope.phone_e164,
                    language=language,
                    policy_facts=policy_facts,
                    order_refs=item.order_refs,
                    fallback_refs=fallback_refs,
                    explicit_address=item.address,
                    text=envelope.text_content,
                    event_db_id=stored_event.id,
                )
        if intent == "handover":
            return await handle_handover(
                connection,
                tenant_code=envelope.tenant_code,
                phone_e164=envelope.phone_e164,
                language=language,
                reason="customer_request",
                text=envelope.text_content,
                event_db_id=stored_event.id,
                policy_version_id=(
                    None if policy_facts is None else policy_facts.policy_version_id
                ),
            )
        if intent == "policy_question":
            if (
                semantic_cache is not None
                and policy_facts is not None
                and not item.order_refs
                and is_cacheable_generic_answer(
                    envelope.text_content, envelope.text_content
                )
            ):
                hit = await semantic_cache.lookup(
                    tenant_code=envelope.tenant_code,
                    policy_version_id=policy_facts.policy_version_id,
                    question=envelope.text_content,
                    language=language.value,
                    timeout_s=remaining_reply_budget(context, settings),
                )
                if hit is not None:
                    telemetry = get_current_telemetry()
                    if telemetry is not None:
                        telemetry.cache_hit = True
                    return HandlerOutcome(
                        reply=hit.reply,
                        intent="policy_question",
                        outcome="answered",
                        resolved_facts_text=policy_facts_text(policy_facts),
                        check_warranty_duration=(
                            policy_facts.warranty_duration_forbidden
                        ),
                        cacheable_generic=False,
                    )
            return await handle_policy_question(
                connection,
                tenant_code=envelope.tenant_code,
                phone_e164=envelope.phone_e164,
                language=language,
                policy_facts=policy_facts,
                text=envelope.text_content,
                order_refs=item.order_refs,
                event_db_id=stored_event.id,
                decision_date=decision_date,
            )
        if intent == "refund_request":
            with observe_span(
                SpanName.HANDLER_REFUND,
                {
                    "tenant": envelope.tenant_code,
                    "phone_masked": mask_phone(envelope.phone_e164),
                },
            ):
                return await handle_refund_request(
                    connection,
                    tenant_code=envelope.tenant_code,
                    phone_e164=envelope.phone_e164,
                    language=language,
                    policy_facts=policy_facts,
                    order_refs=item.order_refs,
                    fallback_refs=fallback_refs,
                    text=envelope.text_content,
                    claim=item.claim,
                    event_db_id=stored_event.id,
                    report_date=decision_date,
                    decision_date=decision_date,
                    settings=settings,
                    vision_input=envelope.image,
                )
    return HandlerOutcome(
        reply=render_template("clarify", language),
        intent=intent,
        outcome="clarified",
        resolved_facts_text=(policy_facts_text(policy_facts) if policy_facts else ""),
        check_warranty_duration=bool(
            policy_facts and policy_facts.warranty_duration_forbidden
        ),
    )


def _merge_outcomes(
    outcomes: list[HandlerOutcome],
) -> tuple[
    str,
    str,
    str,
    tuple[ActionSummary, ...],
    tuple[str, ...],
    str,
    bool,
    tuple[str, ...],
]:
    """Merge one or more handler outcomes into a single reply decision."""
    replies = list(dict.fromkeys(item.reply for item in outcomes if item.reply))
    reply = " ".join(replies)
    actions = tuple(action for item in outcomes for action in item.actions)
    allowed = tuple(
        dict.fromkeys(
            order_id for item in outcomes for order_id in item.allowed_order_ids
        )
    )
    facts = " ; ".join(
        dict.fromkeys(
            item.resolved_facts_text for item in outcomes if item.resolved_facts_text
        )
    )
    order_refs = tuple(
        dict.fromkeys(ref for item in outcomes for ref in item.order_refs)
    )
    check_warranty = any(item.check_warranty_duration for item in outcomes)
    intent = outcomes[0].intent if outcomes else "none"
    outcome_names = {item.outcome for item in outcomes}
    outcome = "clarified"
    for candidate in ACTION_OUTCOME_PRIORITY:
        if candidate in outcome_names:
            outcome = candidate
            break
    return (
        reply,
        intent,
        outcome,
        actions,
        allowed,
        facts,
        check_warranty,
        order_refs,
    )


async def _execute_pending_quote(
    connection: AsyncConnection,
    *,
    envelope: WebhookEnvelope,
    stored_event: StoredEvent,
    policy_facts: PolicyFacts | None,
    quote: PendingQuote,
    language: Language,
) -> HandlerOutcome:
    """Execute one confirmed pending action deterministically (ED-26)."""
    intake = IntakeRepository(connection)
    if quote.action_type == "cancel":
        orders = OrdersRepository(connection)
        order = await orders.get_owned_order(
            envelope.tenant_code, quote.order_id, envelope.phone_e164
        )
        if order is None:
            await intake.clear_pending_quote(envelope.tenant_code, envelope.phone_e164)
            return HandlerOutcome(
                reply=render_template("not-found", language),
                intent="cancel",
                outcome="answered",
            )
        facts = order_facts_block(order, policy_facts)
        check_warranty = bool(policy_facts and policy_facts.warranty_duration_forbidden)
        if is_quarantined(order):
            await intake.clear_pending_quote(envelope.tenant_code, envelope.phone_e164)
            return HandlerOutcome(
                reply=render_template("unknown-status", language),
                intent="cancel",
                outcome="refused",
                allowed_order_ids=(order.order_id,),
                resolved_facts_text=facts,
                check_warranty_duration=check_warranty,
                order_refs=(order.order_id,),
            )
        allowed_policy = (
            None
            if policy_facts is None
            else policy_facts.cancellation_allowed(order.status, order.payment_method)
        )
        if order.status == "cancelled":
            await intake.clear_pending_quote(envelope.tenant_code, envelope.phone_e164)
            return HandlerOutcome(
                reply=render_template(
                    "cancel-already",
                    language,
                    order_id=order.order_id,
                    item=order.item,
                ),
                intent="cancel",
                outcome="answered",
                allowed_order_ids=(order.order_id,),
                resolved_facts_text=facts,
                check_warranty_duration=check_warranty,
                order_refs=(order.order_id,),
            )
        if allowed_policy is not True:
            await intake.clear_pending_quote(envelope.tenant_code, envelope.phone_e164)
            return HandlerOutcome(
                reply=render_template(
                    "cancel-refused",
                    language,
                    order_id=order.order_id,
                    item=order.item,
                    status=order.status,
                ),
                intent="cancel",
                outcome="refused",
                allowed_order_ids=(order.order_id,),
                resolved_facts_text=facts,
                check_warranty_duration=check_warranty,
                order_refs=(order.order_id,),
            )
        previous_status = order.status
        await orders.update_status(
            envelope.tenant_code,
            order.order_id,
            envelope.phone_e164,
            "cancelled",
        )
        await AuditRepository(connection).record(
            actor_type="customer",
            actor_id=envelope.phone_e164,
            action="order_status_updated",
            tenant_code=envelope.tenant_code,
            event_id=stored_event.id,
            payload={
                "order_id": order.order_id,
                "from_status": previous_status,
                "to_status": "cancelled",
                "reason": "confirmation_affirmed",
                "policy_version_id": (
                    None if policy_facts is None else policy_facts.policy_version_id
                ),
            },
        )
        await intake.clear_pending_quote(envelope.tenant_code, envelope.phone_e164)
        return HandlerOutcome(
            reply=render_template(
                "cancel-confirmed",
                language,
                order_id=order.order_id,
                item=order.item,
            ),
            intent="cancel",
            outcome="answered",
            actions=(
                ActionSummary(
                    type="cancel",
                    order_id=order.order_id,
                    status="cancelled",
                    reason="confirmation_affirmed",
                ),
            ),
            allowed_order_ids=(order.order_id,),
            resolved_facts_text=facts,
            check_warranty_duration=check_warranty,
            order_refs=(order.order_id,),
        )
    if quote.action_type == "refund_request":
        actions_repo = ActionRepository(connection)
        audit = AuditRepository(connection)
        request = None
        if quote.action_request_id is not None:
            request = await actions_repo.get_action_request_for_update(
                quote.action_request_id, tenant_code=envelope.tenant_code
            )
        if request is None or request.status != "awaiting_confirmation":
            await intake.clear_pending_quote(envelope.tenant_code, envelope.phone_e164)
            if request is not None:
                return HandlerOutcome(
                    reply=render_template(
                        "refund-status",
                        language,
                        order_id=request.order_id,
                        amount_bdt=str(request.amount_bdt),
                        status=request.status,
                    ),
                    intent="refund_request",
                    outcome="answered",
                    allowed_order_ids=(request.order_id,),
                    resolved_facts_text="",
                )
            return HandlerOutcome(
                reply=render_template("quote-lapsed", language),
                intent="refund_request",
                outcome="clarified",
            )
        if request.is_photo_required and not has_verified_damage_photo(
            request.image_reference, request.vision_verdict
        ):
            template_kind = photo_block_template_kind(
                request.image_reference, request.vision_verdict
            )
            await audit.record(
                actor_type="rule",
                actor_id="photo_gate",
                action="refund_photo_blocked",
                tenant_code=envelope.tenant_code,
                event_id=stored_event.id,
                action_request_id=request.id,
                payload={
                    "order_id": request.order_id,
                    "vision_verdict": request.vision_verdict,
                    "has_image_reference": request.image_reference is not None,
                    "reason": "confirmation_gate_photo_check",
                },
            )
            await intake.clear_pending_quote(envelope.tenant_code, envelope.phone_e164)
            return HandlerOutcome(
                reply=render_template(
                    template_kind, language, order_id=request.order_id
                ),
                intent="refund_request",
                outcome="clarified",
                actions=(
                    ActionSummary(
                        type="refund_request",
                        action_id=request.id,
                        order_id=request.order_id,
                        amount_bdt=request.amount_bdt,
                        status="awaiting_confirmation",
                        reason="photo_verification_required",
                    ),
                ),
                allowed_order_ids=(request.order_id,),
                resolved_facts_text="",
                check_warranty_duration=bool(
                    policy_facts and policy_facts.warranty_duration_forbidden
                ),
                order_refs=(request.order_id,),
            )
        await actions_repo.update_status(request.id, "auto_approved")
        await audit.record(
            actor_type="customer",
            actor_id=envelope.phone_e164,
            action="refund_transition",
            tenant_code=envelope.tenant_code,
            event_id=stored_event.id,
            action_request_id=request.id,
            payload={
                "from": "awaiting_confirmation",
                "to": "auto_approved",
                "affirmative": True,
                "policy_version_id": request.policy_version_id,
            },
        )
        await actions_repo.update_status(request.id, "provider_pending")
        await audit.record(
            actor_type="rule",
            actor_id="confirmation_gate",
            action="refund_transition",
            tenant_code=envelope.tenant_code,
            event_id=stored_event.id,
            action_request_id=request.id,
            payload={"from": "auto_approved", "to": "provider_pending"},
        )
        outbox_payload: dict[str, object] = {"action_request_id": request.id}
        seam = current_failure_seam()
        if seam is not None:
            outbox_payload["failure_seam"] = seam.value
        await actions_repo.enqueue_outbox("refund_execute", outbox_payload)
        await intake.clear_pending_quote(envelope.tenant_code, envelope.phone_e164)
        order = await OrdersRepository(connection).get_owned_order(
            envelope.tenant_code, request.order_id, envelope.phone_e164
        )
        payment_method = None if order is None else order.payment_method
        refund_method = refund_method_description(
            payment_method, policy_facts, language
        )
        facts = ""
        if order is not None:
            facts = order_facts_block(order, policy_facts)
        return HandlerOutcome(
            reply=render_template(
                "refund-confirmed",
                language,
                order_id=request.order_id,
                item=quote.item,
                amount_bdt=str(request.amount_bdt),
                refund_method=refund_method,
            ),
            intent="refund_request",
            outcome="answered",
            actions=(
                ActionSummary(
                    type="refund_request",
                    action_id=request.id,
                    order_id=request.order_id,
                    amount_bdt=request.amount_bdt,
                    status="provider_pending",
                    reason="auto_approved",
                ),
            ),
            allowed_order_ids=(request.order_id,),
            resolved_facts_text=facts,
            check_warranty_duration=bool(
                policy_facts and policy_facts.warranty_duration_forbidden
            ),
            order_refs=(request.order_id,),
        )
    await intake.clear_pending_quote(envelope.tenant_code, envelope.phone_e164)
    return HandlerOutcome(
        reply=render_template("quote-lapsed", language),
        intent="none",
        outcome="clarified",
    )


async def _decline_pending_quote(
    connection: AsyncConnection,
    *,
    envelope: WebhookEnvelope,
    stored_event: StoredEvent,
    quote: PendingQuote,
    language: Language,
) -> HandlerOutcome:
    """Clear a declined quote, lapse any refund and audit the decline."""
    await lapse_refund_if_pending(
        connection,
        tenant_code=envelope.tenant_code,
        phone_e164=envelope.phone_e164,
        event_db_id=stored_event.id,
        reason="declined",
    )
    await IntakeRepository(connection).clear_pending_quote(
        envelope.tenant_code, envelope.phone_e164
    )
    await AuditRepository(connection).record(
        actor_type="customer",
        actor_id=envelope.phone_e164,
        action="quote_declined",
        tenant_code=envelope.tenant_code,
        event_id=stored_event.id,
        action_request_id=quote.action_request_id,
    )
    actions: tuple[ActionSummary, ...] = ()
    if quote.action_type == "refund_request" and quote.action_request_id is not None:
        actions = (
            ActionSummary(
                type="refund_request",
                action_id=quote.action_request_id,
                order_id=quote.order_id,
                amount_bdt=quote.amount_bdt,
                status="lapsed",
                reason="quote_declined",
            ),
        )
    return HandlerOutcome(
        reply=render_template("quote-lapsed", language),
        intent=(
            quote.action_type
            if quote.action_type in {"cancel", "refund_request"}
            else "none"
        ),
        outcome="clarified",
        actions=actions,
        allowed_order_ids=(quote.order_id,),
    )


async def _lapse_expired_quote(
    connection: AsyncConnection,
    *,
    envelope: WebhookEnvelope,
    stored_event: StoredEvent,
    quote: PendingQuote,
    context: PipelineContext,
) -> None:
    """Expire one lapsed quote, lapse its refund and audit the lapse (EC-A-14)."""
    await lapse_refund_if_pending(
        connection,
        tenant_code=envelope.tenant_code,
        phone_e164=envelope.phone_e164,
        event_db_id=stored_event.id,
        reason="ttl_lapsed",
    )
    await IntakeRepository(connection).clear_pending_quote(
        envelope.tenant_code, envelope.phone_e164
    )
    await AuditRepository(connection).record(
        actor_type="system",
        actor_id="confirmation_gate",
        action="quote_lapsed",
        tenant_code=envelope.tenant_code,
        event_id=stored_event.id,
        action_request_id=quote.action_request_id,
        payload={"action_type": quote.action_type, "order_id": quote.order_id},
    )
    context.steps.append(
        {
            "station": "confirmation_gate",
            "result": "lapsed",
            "action": quote.action_type,
        }
    )


async def _run_stations_and_commit(
    connection: AsyncConnection,
    repository: IntakeRepository,
    settings: Settings,
    context: PipelineContext,
    stored_event: StoredEvent,
    gap: str | None,
    llm_client: LlmPort | None = None,
    reset_seq: bool = False,
    semantic_cache: SemanticCache | None = None,
) -> PipelineOutcome:
    """Run the content stations and commit decision and seq together."""
    envelope = context.envelope
    _record_media_steps(context, envelope)
    decision_date = datetime.now(UTC).date()
    policy_facts = await resolve_policy(connection, envelope.tenant_code, decision_date)
    with observe_stage("guardrail_in"), observe_span(SpanName.GUARDRAIL_INPUT):
        input_verdict = await evaluate_input_guardrail(
            envelope.text_content,
            envelope.phone_e164,
            llm_client,
            settings.fast_llm_timeout_s,
        )
        context.steps.append(
            {
                "station": "guardrail_in",
                "verdict": input_verdict.verdict,
                "reason": input_verdict.reason,
                "category": input_verdict.category,
            }
        )
    guardrail_in_status = input_verdict.verdict
    if input_verdict.is_blocked:
        with observe_stage("language"), observe_span(SpanName.LLM_LANGUAGE):
            detection = await _detect_reply_language(context, repository, settings)
        reply = render_template(
            "privacy-refusal" if input_verdict.category == "privacy" else "refusal",
            detection.language,
        )
        if gap is not None:
            context.steps.append(
                {"station": "order", "result": "gap_processed", "gap": gap}
            )
        decision_id = await _persist_decision_and_audit(
            connection,
            repository,
            context,
            stored_event,
            intent="none",
            language=detection.language,
            language_confidence=detection.confidence,
            outcome="blocked",
            reply=reply,
            guardrail_in=guardrail_in_status,
            guardrail_out=None,
            policy_facts=policy_facts,
            actions=(),
            advance_seq=True,
            reset_seq=reset_seq,
        )
        return PipelineOutcome(
            status="processed",
            duplicate=False,
            language=detection.language.value,
            reply=reply,
            decision_id=decision_reference(decision_id),
            actions=[],
            policy_version=policy_version_label(envelope.tenant_code, policy_facts),
        )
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
        is_deterministic_short_reply = is_affirmative(
            envelope.text_content, settings.confirmation_affirmatives
        ) or is_decline(envelope.text_content)
        if (
            not contentless
            and not is_deterministic_short_reply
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
    outcome_name = "clarified"
    reply = render_template("clarify", detection.language)
    actions: tuple[ActionSummary, ...] = ()
    allowed_ids: tuple[str, ...] = ()
    facts_text = policy_facts_text(policy_facts) if policy_facts else ""
    check_warranty = bool(policy_facts and policy_facts.warranty_duration_forbidden)
    cacheable_generic = False
    pending_handled = False
    guardrail_out_status: str | None = "pass"

    raw_pending, pending_expires_at = await repository.get_pending_quote_state(
        envelope.tenant_code, envelope.phone_e164
    )
    pending_quote: PendingQuote | None = None
    if raw_pending is not None:
        try:
            pending_quote = PendingQuote.model_validate(raw_pending)
        except ValueError:
            pending_quote = None
    if pending_quote is not None:
        if pending_expires_at is not None and pending_expires_at <= datetime.now(UTC):
            await _lapse_expired_quote(
                connection,
                envelope=envelope,
                stored_event=stored_event,
                quote=pending_quote,
                context=context,
            )
            pending_quote = None
        elif not contentless and is_affirmative(
            envelope.text_content, settings.confirmation_affirmatives
        ):
            context.steps.append(
                {
                    "station": "confirmation_gate",
                    "result": "confirmed",
                    "action": pending_quote.action_type,
                }
            )
            outcome = await _execute_pending_quote(
                connection,
                envelope=envelope,
                stored_event=stored_event,
                policy_facts=policy_facts,
                quote=pending_quote,
                language=detection.language,
            )
            (
                reply,
                intent,
                outcome_name,
                actions,
                allowed_ids,
                facts_text,
                check_warranty,
                _order_refs,
            ) = _merge_outcomes([outcome])
            pending_handled = True
        elif not contentless and is_decline(envelope.text_content):
            context.steps.append(
                {
                    "station": "confirmation_gate",
                    "result": "declined",
                    "action": pending_quote.action_type,
                }
            )
            outcome = await _decline_pending_quote(
                connection,
                envelope=envelope,
                stored_event=stored_event,
                quote=pending_quote,
                language=detection.language,
            )
            (
                reply,
                intent,
                outcome_name,
                actions,
                allowed_ids,
                facts_text,
                check_warranty,
                _order_refs,
            ) = _merge_outcomes([outcome])
            pending_handled = True
    elif not contentless and is_affirmative(
        envelope.text_content, settings.confirmation_affirmatives
    ):
        context.steps.append(
            {"station": "confirmation_gate", "result": "no_pending_action"}
        )
        reply = render_template("polite-prompt", detection.language)
        outcome_name = "clarified"
        pending_handled = True

    if (
        not pending_handled
        and not contentless
        and policy_facts is not None
        and policy_facts.photo_required
        and customer_has_no_photo(envelope.text_content)
    ):
        fallback_refs_for_photo = await repository.get_last_referenced_order_refs(
            envelope.tenant_code, envelope.phone_e164
        )
        audit = AuditRepository(connection)
        for order_id in fallback_refs_for_photo:
            if await audit.has_photo_requirement_for_order(
                tenant_code=envelope.tenant_code,
                phone_e164=envelope.phone_e164,
                order_id=order_id,
            ):
                outcome = await handle_handover(
                    connection,
                    tenant_code=envelope.tenant_code,
                    phone_e164=envelope.phone_e164,
                    language=detection.language,
                    reason="photo_required_no_photo",
                    text=envelope.text_content,
                    event_db_id=stored_event.id,
                    policy_version_id=policy_facts.policy_version_id,
                    reply_template="photo-cannot-provide",
                )
                (
                    reply,
                    intent,
                    outcome_name,
                    actions,
                    allowed_ids,
                    facts_text,
                    check_warranty,
                    _order_refs,
                ) = _merge_outcomes([outcome])
                context.steps.append(
                    {
                        "station": "intent",
                        "intent": "handover",
                        "order_refs": [order_id],
                    }
                )
                context.steps.append(
                    {
                        "station": "photo_gate",
                        "result": "customer_no_photo_handover",
                        "order_id": order_id,
                    }
                )
                pending_handled = True
                break
    if not pending_handled:
        if contentless:
            context.steps.append(
                {"station": "contentless_pre_screen", "result": "no_content"}
            )
            reply = _contentless_reply(envelope, detection.language)
            outcome_name = "clarified"
        else:
            with (
                observe_stage("intent"),
                observe_span(SpanName.LLM_INTENT, {"prompt_id": "intent-extractor"}),
            ):
                fallback_refs = await repository.get_last_referenced_order_refs(
                    envelope.tenant_code, envelope.phone_e164
                )
                conversation_facts = (
                    "last referenced order ids: " + ", ".join(fallback_refs)
                    if fallback_refs
                    else ""
                )
                extraction = await _extract_intent(
                    llm_client,
                    envelope.text_content,
                    settings.deep_llm_timeout_s,
                    conversation_facts=conversation_facts,
                    fallback_refs=fallback_refs,
                )
            if (
                extraction.intent == "none"
                and not extraction.additional_intents
                and has_alphabetic_content(envelope.text_content)
            ):
                deterministic = deterministic_extract_intent(
                    envelope.text_content, fallback_refs
                )
                if deterministic.intent != "none":
                    extraction = deterministic
                    context.steps.append(
                        {"station": "intent", "result": "deterministic_fallback"}
                    )
            context.steps.append(
                {
                    "station": "intent",
                    "intent": extraction.intent,
                    "order_refs": extraction.order_refs,
                    "additional_intents": [
                        item.intent for item in extraction.additional_intents
                    ],
                }
            )
            items: list[IntentItem] = []
            if extraction.intent != "none":
                items.append(
                    IntentItem(
                        intent=extraction.intent,
                        order_refs=extraction.order_refs,
                        address=extraction.address,
                        claim=extraction.claim,
                    )
                )
            for extra in extraction.additional_intents:
                if extra.intent != "none":
                    items.append(extra)
            if not items:
                reply = render_template("clarify", detection.language)
                outcome_name = "clarified"
            else:
                outcomes: list[HandlerOutcome] = []
                for item in items:
                    outcomes.append(
                        await _route_single_intent(
                            connection,
                            context,
                            settings,
                            envelope,
                            stored_event,
                            policy_facts,
                            item,
                            detection.language,
                            llm_client,
                            semantic_cache,
                            fallback_refs,
                            decision_date,
                        )
                    )
                (
                    reply,
                    intent,
                    outcome_name,
                    actions,
                    allowed_ids,
                    facts_text,
                    check_warranty,
                    _order_refs,
                ) = _merge_outcomes(outcomes)
                cacheable_generic = (
                    len(outcomes) == 1
                    and outcomes[0].cacheable_generic
                    and len(items) == 1
                )

    with observe_stage("guardrail_out"), observe_span(SpanName.GUARDRAIL_OUTPUT):
        verdict_out = await evaluate_output_guardrail(
            reply,
            allowed_order_ids=set(allowed_ids),
            sender_phone_e164=envelope.phone_e164,
            resolved_facts_text=facts_text,
            check_warranty_duration=check_warranty,
            llm_client=llm_client,
            timeout_s=settings.fast_llm_timeout_s,
        )
        guardrail_out_status = verdict_out.verdict
        context.steps.append(
            {
                "station": "guardrail_out",
                "verdict": verdict_out.verdict,
                "reason": verdict_out.reason,
                "category": verdict_out.category,
            }
        )
        if verdict_out.is_blocked:
            reply = render_template("clarify", detection.language)
            actions = ()
            cacheable_generic = False
        elif (
            cacheable_generic
            and semantic_cache is not None
            and policy_facts is not None
        ):
            await semantic_cache.store(
                tenant_code=envelope.tenant_code,
                policy_version_id=policy_facts.policy_version_id,
                question=envelope.text_content,
                language=detection.language.value,
                reply=reply,
                timeout_s=remaining_reply_budget(context, settings),
            )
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
        outcome=outcome_name,
        reply=reply,
        guardrail_in=guardrail_in_status,
        guardrail_out=guardrail_out_status,
        policy_facts=policy_facts,
        actions=actions,
        advance_seq=True,
        reset_seq=reset_seq,
    )
    return PipelineOutcome(
        status="processed",
        duplicate=False,
        language=detection.language.value,
        reply=reply,
        decision_id=decision_reference(decision_id),
        actions=[action.model_dump(exclude_none=True) for action in actions],
        policy_version=policy_version_label(envelope.tenant_code, policy_facts),
    )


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
    guardrail_in: str,
    guardrail_out: str | None,
    policy_facts: PolicyFacts | None,
    actions: tuple[ActionSummary, ...],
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
    action_dicts = [action.model_dump(exclude_none=True) for action in actions]
    if actions:
        context.steps.append({"station": "actions", "actions": action_dicts})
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
            guardrail_in=guardrail_in,
            outcome=outcome,
            reply=reply,
            policy_version_id=(
                None if policy_facts is None else policy_facts.policy_version_id
            ),
            guardrail_out=guardrail_out,
        )
        await AuditRepository(connection).record(
            actor_type="rule",
            actor_id="supervisor",
            action="decision_recorded",
            tenant_code=envelope.tenant_code,
            event_id=stored_event.id,
            decision_id=decision_id,
            payload={
                "intent": intent,
                "outcome": outcome,
                "language": language.value,
                "policy_version_id": (
                    None if policy_facts is None else policy_facts.policy_version_id
                ),
                "guardrail_in": guardrail_in,
                "guardrail_out": guardrail_out,
                "actions": action_dicts,
            },
        )
        if telemetry is not None:
            telemetry.actions.extend(action_dicts)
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
