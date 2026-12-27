"""Static reply templates in the three registers (SPEC Section 10).

A downed model still answers in language: every user facing fallback has a
static file per register under templates/{bn,banglish,en}/. The loader reads
each file once and caches it, so runtime never re-opens a file per message.
Paths resolve against this module, never the process working directory.
The confirmation quote takes an action summary placeholder; the rest are
fixed strings.
"""

from functools import cache
from pathlib import Path

from src.domain.language import Language

TEMPLATE_KINDS: tuple[str, ...] = (
    "polite-prompt",
    "image-received",
    "refusal",
    "error",
    "not-found",
    "unknown-status",
    "clarify",
    "handover-confirm",
    "confirmation-quote",
    "privacy-refusal",
    "warranty-statement",
    "rate-limited",
    "cancel-confirmed",
    "cancel-already",
    "cancel-refused",
    "address-updated",
    "address-unchanged",
    "address-refused",
    "address-missing",
    "quote-lapsed",
    "refund-pending-approval",
    "refund-confirmed",
    "refund-status",
    "refund-refused",
    "photo-required",
    "photo-cannot-provide",
    "photo-not-damaged",
    "photo-uncertain",
    "photo-unavailable",
    "policy-return-window",
    "policy-return-window-generic",
    "policy-delivery",
    "policy-cancellation",
)

TEMPLATES_ROOT: Path = Path(__file__).resolve().parent / "templates"


@cache
def _load_template(kind: str, language: str) -> str:
    """Read one template file, cached for the process lifetime."""
    path = TEMPLATES_ROOT / language / f"{kind}.txt"
    with open(path, encoding="utf-8") as template_file:
        return template_file.read().strip()


def render_template(
    kind: str,
    language: Language,
    action_summary: str = "",
    **values: str,
) -> str:
    """Render one template in the requested register with named values.

    The confirmation quote carries the action summary and the action and
    policy templates carry named placeholders. Unknown kinds or registers
    fail loudly instead of returning a silent empty reply.
    """
    if kind not in TEMPLATE_KINDS:
        raise ValueError(f"unknown template kind: {kind}")
    template = _load_template(kind, language.value)
    if "{" in template:
        return template.format(action_summary=action_summary, **values)
    return template
