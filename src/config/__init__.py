"""Configuration package: typed settings, bounded enums, verified pricing.

Everything the application needs from its environment is parsed and validated
here exactly once (ED-24). Feature modules import :func:`get_settings` and
never read environment variables themselves.
"""

from src.config.enums import Environment, LlmProvider, StaffRole
from src.config.pricing import LlmModelPricing, cost_usd, find_pricing
from src.config.settings import Settings, StaffUserSpec, get_settings

__all__ = [
    "Environment",
    "LlmModelPricing",
    "LlmProvider",
    "Settings",
    "StaffRole",
    "StaffUserSpec",
    "cost_usd",
    "find_pricing",
    "get_settings",
]
