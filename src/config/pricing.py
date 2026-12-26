"""LLM pricing table with verified rates (ED-07, ED-23).

Every rate below was verified against the providers' published price lists
on 2026-12-25 or 2026-12-26 (the OpenRouter row was rechecked for audio
input pricing when media cost accounting landed) and is recorded with that
``verified_date`` so staleness is visible in the data itself, not in a
comment. Rates are USD per 1M tokens and all cost arithmetic is Decimal
(ED-23): no float ever touches a price.

Built-in rows carry only the models this deployment pins (ED-07: OpenRouter
flash-lite class primary, Gemini direct fallback, Gemini Transcribe 1 voice
fallback, Gemini embeddings for the semantic cache). Choosing a model
without a pricing row fails at startup, so cost accounting can never
silently report zero.
"""

from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from pydantic import BaseModel, ConfigDict, Field

from src.config.enums import LlmProvider

VERIFIED_ON: date = date(2026, 12, 25)
"""Date the built-in rates were checked against the published price lists.

The Gemini direct row moved to gemini-3.1-flash-lite on 2026-12-25: the live
smoke call proved gemini-2.5-flash-lite is closed to new Gemini direct users
(HTTP 404 with a migration notice), while OpenRouter continues to serve the
2.5 model for the primary path.
"""

VERIFIED_MEDIA_ON: date = date(2026, 12, 26)
"""Date the media audio input and Gemini Transcribe 1 rates were verified."""

USD_RECORD_QUANTUM: Decimal = Decimal("0.000001")
"""Six decimal places, the llm_usage cost_usd column precision (SPEC 6)."""

TOKENS_PER_MILLION: Decimal = Decimal(1_000_000)


class LlmModelPricing(BaseModel):
    """One verified per-model price row (provider, model, rates, pin date)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    provider: LlmProvider
    model: str = Field(min_length=1)
    input_usd_per_million_tokens: Decimal = Field(ge=Decimal("0"))
    cached_input_usd_per_million_tokens: Decimal = Field(ge=Decimal("0"))
    output_usd_per_million_tokens: Decimal = Field(ge=Decimal("0"))
    audio_input_usd_per_million_tokens: Decimal | None = Field(
        default=None, ge=Decimal("0")
    )
    verified_date: date


BUILTIN_LLM_PRICING: tuple[LlmModelPricing, ...] = (
    LlmModelPricing(
        provider=LlmProvider.OPENROUTER,
        model="google/gemini-2.5-flash-lite",
        input_usd_per_million_tokens=Decimal("0.10"),
        cached_input_usd_per_million_tokens=Decimal("0.01"),
        output_usd_per_million_tokens=Decimal("0.40"),
        audio_input_usd_per_million_tokens=Decimal("0.30"),
        verified_date=VERIFIED_MEDIA_ON,
    ),
    LlmModelPricing(
        provider=LlmProvider.GEMINI,
        model="gemini-3.1-flash-lite",
        input_usd_per_million_tokens=Decimal("0.25"),
        cached_input_usd_per_million_tokens=Decimal("0.025"),
        output_usd_per_million_tokens=Decimal("1.50"),
        verified_date=VERIFIED_ON,
    ),
    LlmModelPricing(
        provider=LlmProvider.GEMINI,
        model="gemini-transcribe-1",
        input_usd_per_million_tokens=Decimal("1.25"),
        cached_input_usd_per_million_tokens=Decimal("0"),
        output_usd_per_million_tokens=Decimal("7.50"),
        audio_input_usd_per_million_tokens=Decimal("1.25"),
        verified_date=VERIFIED_MEDIA_ON,
    ),
    LlmModelPricing(
        provider=LlmProvider.GEMINI,
        model="gemini-embedding-001",
        input_usd_per_million_tokens=Decimal("0.15"),
        cached_input_usd_per_million_tokens=Decimal("0"),
        output_usd_per_million_tokens=Decimal("0"),
        verified_date=VERIFIED_ON,
    ),
)


def find_pricing(provider: LlmProvider, model: str) -> LlmModelPricing | None:
    """Return the pricing row for a provider and model, or None when absent.

    A None result means the model was never priced here: callers must refuse
    to record a zero cost silently and surface the gap instead (FR-25).
    """
    for entry in BUILTIN_LLM_PRICING:
        if entry.provider is provider and entry.model == model:
            return entry
    return None


def cost_usd(
    pricing: LlmModelPricing,
    prompt_tokens: int,
    cached_tokens: int,
    completion_tokens: int,
    *,
    audio_input: bool = False,
) -> Decimal:
    """Cost of one call in USD from the SPEC Section 8 formula.

    (prompt - cached) at the input rate, plus cached tokens at the cached
    rate, plus completion tokens at the output rate, all per 1M tokens.
    Audio prompt calls use the verified audio input rate when the model has
    one. Cached tokens above the prompt total are a bookkeeping defect and
    raise.
    """
    if cached_tokens > prompt_tokens:
        raise ValueError(
            "cached tokens cannot exceed the total prompt tokens: "
            f"prompt={prompt_tokens} cached={cached_tokens}"
        )
    uncached_tokens = prompt_tokens - cached_tokens
    input_rate = pricing.input_usd_per_million_tokens
    if audio_input and pricing.audio_input_usd_per_million_tokens is not None:
        input_rate = pricing.audio_input_usd_per_million_tokens
    return (
        Decimal(uncached_tokens) * input_rate
        + Decimal(cached_tokens) * pricing.cached_input_usd_per_million_tokens
        + Decimal(completion_tokens) * pricing.output_usd_per_million_tokens
    ) / TOKENS_PER_MILLION


def cost_usd_for_call(
    provider: LlmProvider,
    model: str,
    prompt_tokens: int,
    cached_tokens: int,
    completion_tokens: int,
) -> Decimal:
    """Cost of one call, resolving the pricing row from the built-in table."""
    pricing = find_pricing(provider, model)
    if pricing is None:
        raise LookupError(
            f"no pricing row for provider={provider.value} model={model}; "
            "add a verified row to BUILTIN_LLM_PRICING before the model is used"
        )
    return cost_usd(pricing, prompt_tokens, cached_tokens, completion_tokens)


def round_usd_cost(cost: Decimal) -> Decimal:
    """Quantize a USD cost to the record boundary (ED-23)."""
    return cost.quantize(USD_RECORD_QUANTUM, rounding=ROUND_HALF_UP)
