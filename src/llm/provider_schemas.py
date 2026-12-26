"""Strict provider payload models (SPEC 8, type-safety skill).

Every provider JSON body is parsed into these immutable models before any
usage number reaches feature code (ED-21: no provider SDK, plain HTTP only).
"""

from pydantic import BaseModel, ConfigDict, Field


class OpenRouterPromptTokensDetails(BaseModel):
    """OpenRouter cached token breakdown."""

    model_config = ConfigDict(extra="ignore", frozen=True)

    cached_tokens: int = Field(default=0, ge=0)


class OpenRouterUsage(BaseModel):
    """Token accounting reported by OpenRouter."""

    model_config = ConfigDict(extra="ignore", frozen=True)

    prompt_tokens: int = Field(ge=0)
    completion_tokens: int = Field(ge=0)
    prompt_tokens_details: OpenRouterPromptTokensDetails | None = None


class OpenRouterMessage(BaseModel):
    """One assistant message returned by OpenRouter."""

    model_config = ConfigDict(extra="ignore", frozen=True)

    content: str


class OpenRouterChoice(BaseModel):
    """One completion choice."""

    model_config = ConfigDict(extra="ignore", frozen=True)

    message: OpenRouterMessage


class OpenRouterCompletionResponse(BaseModel):
    """OpenRouter chat completion response."""

    model_config = ConfigDict(extra="ignore", frozen=True)

    choices: tuple[OpenRouterChoice, ...] = ()
    usage: OpenRouterUsage


class GeminiPart(BaseModel):
    """One content part in a Gemini candidate."""

    model_config = ConfigDict(extra="ignore", frozen=True)

    text: str = ""


class GeminiContent(BaseModel):
    """One Gemini message content block."""

    model_config = ConfigDict(extra="ignore", frozen=True)

    parts: tuple[GeminiPart, ...] = ()


class GeminiCandidate(BaseModel):
    """One Gemini generation candidate."""

    model_config = ConfigDict(extra="ignore", frozen=True)

    content: GeminiContent


class GeminiUsageMetadata(BaseModel):
    """Gemini token accounting."""

    model_config = ConfigDict(extra="ignore", frozen=True)

    prompt_token_count: int = Field(default=0, ge=0, alias="promptTokenCount")
    completion_token_count: int = Field(default=0, ge=0, alias="candidatesTokenCount")
    cached_token_count: int = Field(default=0, ge=0, alias="cachedContentTokenCount")


class GeminiGenerateContentResponse(BaseModel):
    """Gemini generateContent response."""

    model_config = ConfigDict(extra="ignore", frozen=True)

    candidates: tuple[GeminiCandidate, ...] = ()
    usage_metadata: GeminiUsageMetadata = Field(alias="usageMetadata")


class GeminiEmbedding(BaseModel):
    """One embedding vector returned by batchEmbedContents."""

    model_config = ConfigDict(extra="ignore", frozen=True)

    values: tuple[float, ...]


class GeminiEmbeddingUsage(BaseModel):
    """Optional embedding usage metadata (dict shape, never a list)."""

    model_config = ConfigDict(extra="ignore", frozen=True)

    prompt_token_count: int = Field(default=0, ge=0, alias="promptTokenCount")
    total_token_count: int = Field(default=0, ge=0, alias="totalTokenCount")


class GeminiEmbeddingResponse(BaseModel):
    """Gemini batchEmbedContents response."""

    model_config = ConfigDict(extra="ignore", frozen=True)

    embeddings: tuple[GeminiEmbedding, ...] = ()
    usage_metadata: GeminiEmbeddingUsage | None = Field(
        default=None, alias="usageMetadata"
    )


class OpenAiMessage(BaseModel):
    """One chat completion message returned by an OpenAI compatible API."""

    model_config = ConfigDict(extra="ignore", frozen=True)

    content: str | None = None


class OpenAiChoice(BaseModel):
    """One OpenAI compatible completion choice."""

    model_config = ConfigDict(extra="ignore", frozen=True)

    message: OpenAiMessage


class OpenAiUsage(BaseModel):
    """Token accounting returned by an OpenAI compatible endpoint."""

    model_config = ConfigDict(extra="ignore", frozen=True)

    prompt_tokens: int = Field(default=0, ge=0)
    completion_tokens: int = Field(default=0, ge=0)
    prompt_tokens_details: OpenRouterPromptTokensDetails | None = None


class OpenAiChatResponse(BaseModel):
    """OpenAI compatible chat completion response for media adapters."""

    model_config = ConfigDict(extra="ignore", frozen=True)

    choices: tuple[OpenAiChoice, ...] = ()
    usage: OpenAiUsage | None = None


class OpenAiTranscriptionResponse(BaseModel):
    """OpenAI compatible audio transcription response."""

    model_config = ConfigDict(extra="ignore", frozen=True)

    text: str = ""
