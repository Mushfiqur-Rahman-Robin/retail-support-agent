"""Typed provider response models (type-safety skill: parse, do not validate).

Provider JSON is external data: it is parsed into these strict models at the
adapter boundary, so no ``Any`` propagates past the HTTP response.
"""

from pydantic import BaseModel, Field


class OpenRouterPromptTokensDetails(BaseModel):
    """The cached token detail block of the OpenRouter usage payload."""

    cached_tokens: int = Field(default=0, ge=0)


class OpenRouterUsage(BaseModel):
    """The OpenRouter usage payload (U-04)."""

    prompt_tokens: int = Field(default=0, ge=0)
    completion_tokens: int = Field(default=0, ge=0)
    prompt_tokens_details: OpenRouterPromptTokensDetails | None = None


class OpenRouterMessage(BaseModel):
    """One choice message of the OpenRouter response."""

    content: str = ""


class OpenRouterChoice(BaseModel):
    """One completion choice."""

    message: OpenRouterMessage


class OpenRouterCompletionResponse(BaseModel):
    """The parsed OpenRouter completion response."""

    choices: list[OpenRouterChoice] = []
    usage: OpenRouterUsage = Field(default_factory=OpenRouterUsage)


class GeminiPart(BaseModel):
    """One content part of the Gemini response."""

    text: str = ""


class GeminiContent(BaseModel):
    """One candidate content block."""

    parts: list[GeminiPart] = []


class GeminiCandidate(BaseModel):
    """One completion candidate."""

    content: GeminiContent = Field(default_factory=GeminiContent)


class GeminiUsageMetadata(BaseModel):
    """The Gemini usage payload (U-04)."""

    prompt_token_count: int = Field(default=0, alias="promptTokenCount", ge=0)
    completion_token_count: int = Field(default=0, alias="candidatesTokenCount", ge=0)
    cached_token_count: int = Field(default=0, alias="cachedContentTokenCount", ge=0)


class GeminiGenerateContentResponse(BaseModel):
    """The parsed Gemini generateContent response."""

    candidates: list[GeminiCandidate] = []
    usage_metadata: GeminiUsageMetadata = Field(
        default_factory=GeminiUsageMetadata, alias="usageMetadata"
    )
