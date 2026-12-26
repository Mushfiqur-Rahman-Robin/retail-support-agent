"""Bounded choice enums shared by the configuration module (type-safety skill).

Every bounded configuration set lives here as an enum so parsing rejects
anything outside the set at startup instead of letting a stray string reach
feature code.
"""

from enum import StrEnum


class Environment(StrEnum):
    """Deployment environment, from SPEC Section 18 ENVIRONMENT."""

    DEV = "dev"
    STAGING = "staging"
    PRODUCTION = "production"


class LlmProvider(StrEnum):
    """LLM adapter choice, from SPEC Section 18 DEFAULT_LLM_PROVIDER."""

    OPENROUTER = "openrouter"
    GEMINI = "gemini"
    OPENAI = "openai"
    ANTHROPIC = "anthropic"


class MediaProvider(StrEnum):
    """Media adapter choice for voice and vision (ED-52, ED-53, ED-63)."""

    OPENROUTER_GEMINI = "openrouter_gemini"
    OPENAI_COMPATIBLE = "openai_compatible"


class StaffRole(StrEnum):
    """Staff authorization role, from SPEC Section 6 staff_users (ED-25)."""

    VIEWER = "viewer"
    APPROVER = "approver"
    ADMIN = "admin"
