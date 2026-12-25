"""Guardrail services: deterministic screens plus fail closed classifier (GRD-1).

Both guardrails fail closed. Deterministic rules decide clear cases; the
classifier agent is consulted only for uncertainty and a failure, timeout,
invalid output or budget breach blocks. Every blocked path returns a stable
reason for the decision row.
"""

from pydantic import BaseModel, ConfigDict, Field

from src.domain.ports import (
    AllProvidersDownError,
    ChatMessage,
    InvalidOutputError,
    LlmPort,
    TokenBudgetExceededError,
)
from src.guardrails.screens import (
    GuardrailVerdict,
    extract_numeric_tokens,
    input_needs_classifier,
    output_needs_classifier,
    screen_input_deterministic,
    screen_output_deterministic,
)


class ClassifierDecision(BaseModel):
    """The guardrail classifier's strict output contract (SPEC Section 8)."""

    model_config = ConfigDict(extra="forbid")

    verdict: str = Field(pattern="^(pass|block)$")
    reason: str = Field(min_length=1)


async def _classify(
    llm_client: LlmPort,
    text: str,
    mode: str,
    timeout_s: float,
) -> GuardrailVerdict:
    """Run the classifier for one uncertain text, failing closed on errors."""
    try:
        parsed, _ = await llm_client.complete_structured(
            "guardrail-classifier",
            "v1",
            (ChatMessage(role="user", content=f"Mode: {mode}\nText: {text}"),),
            ClassifierDecision,
            max_output_tokens=100,
            timeout_s=timeout_s,
        )
    except (
        AllProvidersDownError,
        InvalidOutputError,
        TokenBudgetExceededError,
    ):
        return GuardrailVerdict(
            verdict="block",
            reason="classifier_unavailable",
            category=f"classifier_{mode}",
        )
    if parsed.verdict == "block":
        reason = f"classifier:{parsed.reason}"
        return GuardrailVerdict(
            verdict="block",
            reason=reason[:200],
            category=f"classifier_{mode}",
        )
    return GuardrailVerdict(
        verdict="pass",
        reason="classifier_pass",
        category=f"classifier_{mode}",
    )


async def evaluate_input_guardrail(
    text: str,
    sender_phone_e164: str,
    llm_client: LlmPort | None,
    timeout_s: float,
) -> GuardrailVerdict:
    """Evaluate one inbound message, rules first and classifier on uncertainty."""
    verdict = screen_input_deterministic(text, sender_phone_e164)
    if verdict.is_blocked:
        return verdict
    if not input_needs_classifier(text):
        return verdict
    if llm_client is None:
        return GuardrailVerdict(
            verdict="block",
            reason="classifier_unavailable",
            category="classifier_input",
        )
    return await _classify(llm_client, text, "input", timeout_s)


async def evaluate_output_guardrail(
    draft: str,
    *,
    allowed_order_ids: set[str],
    sender_phone_e164: str,
    resolved_facts_text: str,
    check_warranty_duration: bool,
    llm_client: LlmPort | None,
    timeout_s: float,
) -> GuardrailVerdict:
    """Evaluate one reply draft against the customer's resolved facts."""
    allowed_numbers = extract_numeric_tokens(resolved_facts_text)
    verdict = screen_output_deterministic(
        draft,
        allowed_order_ids=allowed_order_ids,
        sender_phone_e164=sender_phone_e164,
        allowed_numbers=allowed_numbers,
        check_warranty_duration=check_warranty_duration,
    )
    if verdict.is_blocked:
        return verdict
    if not output_needs_classifier(draft):
        return verdict
    if llm_client is None:
        return GuardrailVerdict(
            verdict="block",
            reason="classifier_unavailable",
            category="classifier_output",
        )
    return await _classify(llm_client, draft, "output", timeout_s)
