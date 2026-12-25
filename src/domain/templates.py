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
)

TEMPLATES_ROOT: Path = Path(__file__).resolve().parent / "templates"


@cache
def _load_template(kind: str, language: str) -> str:
    """Read one template file, cached for the process lifetime."""
    path = TEMPLATES_ROOT / language / f"{kind}.txt"
    with open(path, encoding="utf-8") as template_file:
        return template_file.read().strip()


def render_template(kind: str, language: Language, action_summary: str = "") -> str:
    """Render one template in the requested register.

    Only the confirmation quote carries content: the action summary is
    interpolated into its placeholder. Unknown kinds or registers fail
    loudly instead of returning a silent empty reply.
    """
    if kind not in TEMPLATE_KINDS:
        raise ValueError(f"unknown template kind: {kind}")
    template = _load_template(kind, language.value)
    if "{action_summary}" in template:
        return template.format(action_summary=action_summary)
    return template
