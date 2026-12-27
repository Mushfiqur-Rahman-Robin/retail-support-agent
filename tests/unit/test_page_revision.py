"""Unit tests for the six character UI revision display helper."""

from src.api.page_routes import format_display_revision


def test_display_revision_shortens_full_sha_to_six_chars() -> None:
    full = "55361e1552c34014adeb6afcbefb0ba45ebe4a37"  # pragma: allowlist secret
    assert format_display_revision(full) == "55361e"


def test_display_revision_keeps_short_values_unchanged() -> None:
    assert format_display_revision("dev") == "dev"
    assert format_display_revision("  ") == ""
