"""Prompt store: versioned prompts with recorded ids and versions (U-06).

Prompts live as files under src/llm/prompts/. The loader resolves the id and
version from the file name, caches the content, and fails loudly on an
unknown prompt so a missing file never silently degrades a call.
"""

from functools import cache
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

PROMPTS_ROOT: Path = Path(__file__).resolve().parent / "prompts"


class LoadedPrompt(BaseModel):
    """One loaded prompt with its identity (U-06)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    prompt_id: str = Field(min_length=1)
    version: str = Field(min_length=1)
    content: str = Field(min_length=1)


@cache
def _load_prompt_file(prompt_id: str, version: str) -> str:
    """Read one prompt file, cached for the process lifetime."""
    path = PROMPTS_ROOT / f"{prompt_id}.{version}.txt"
    with open(path, encoding="utf-8") as prompt_file:
        return prompt_file.read().strip()


def load_prompt(prompt_id: str, version: str = "v1") -> LoadedPrompt:
    """Load one versioned prompt, failing loudly when absent."""
    known_ids = (
        "lang-detector",
        "intent-extractor",
        "reply-composer",
        "guardrail-classifier",
        "vision-item-check",
        "speech-transcribe",
    )
    if prompt_id not in known_ids:
        raise ValueError(f"unknown prompt id: {prompt_id}")
    return LoadedPrompt(
        prompt_id=prompt_id,
        version=version,
        content=_load_prompt_file(prompt_id, version),
    )
