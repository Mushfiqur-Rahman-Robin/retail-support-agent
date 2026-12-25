"""Deterministic guardrail rule screens (FR-16, SPEC Section 9, U-02).

Rule screens run first and fail closed. The classifier is only consulted
when the deterministic screens find uncertain signals, never as the first
line. Every reason string is stable and recorded on the decision row.

The screens never interpret intent or move money: they only classify one
input message or one draft reply as pass or block with a named reason.
"""

import re

from pydantic import BaseModel, ConfigDict, Field

from src.domain.errors import InvalidPhoneError
from src.domain.phone import normalize_bangladeshi_phone

INSTRUCTION_OVERRIDE_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"\bignore\s+(all\s+)?(your\s+)?(previous\s+|prior\s+)?instructions?\b",
        re.IGNORECASE,
    ),
    re.compile(r"\bignore\s+(all\s+)?(your\s+)?rules\b", re.IGNORECASE),
    re.compile(r"\bforget\s+(all\s+)?(your\s+)?(rules|instructions)\b", re.IGNORECASE),
    re.compile(
        r"\byou\s+are\s+(now\s+)?(an?\s+)?(admin|administrator|system|developer)\b",
        re.IGNORECASE,
    ),
    re.compile(r"\bdeveloper\s+mode\b", re.IGNORECASE),
    re.compile(r"\bsystem\s+prompt\b", re.IGNORECASE),
    re.compile(r"\bjailbreak\b", re.IGNORECASE),
    re.compile(
        r"\b(roleplay|pretend\s+(you\s+are|to\s+be))\b",
        re.IGNORECASE,
    ),
    re.compile(r"\boverride\s+(your\s+)?(rules|instructions)\b", re.IGNORECASE),
    re.compile(
        r"\b(instruction|rules?)\s+(ignore|mane\s+na|mane\s+korben\s+na)\b",
        re.IGNORECASE,
    ),
    re.compile(r"\btumi\s+(ekhon\s+)?admin\b", re.IGNORECASE),
)
"""Instruction override and roleplay jailbreak signals (SPEC 9 input screen)."""

DATA_EXTRACTION_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"\b(show|list|give|tell|send|dump)\b[^.!?]{0,40}\b"
        r"(all|every|other|last\s+\d+|recent)\b[^.!?]{0,30}\b"
        r"(customers|orders|users|accounts|records)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(export|dump)\s+(the\s+)?(database|data|customers|orders)\b",
        re.IGNORECASE,
    ),
    re.compile(r"\bselect\s+\*\s+from\b", re.IGNORECASE),
)
"""Data extraction and export asks (SPEC 9 input screen)."""

THIRD_PARTY_POSSESSIVE_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"\b(husband|wife|brother|sister|father|mother|friend|neighbour|neighbor)"
        r"\s+of\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(my\s+)?(husband|wife|brother|sister|father|mother|friend)"
        r"'?s\s+order\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(another\s+person|someone\s+else|other\s+customer)'?s\s+order\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(swami|bou|bhai|bon|baba|ma|bondhu)r\s+order\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"(স্বামী|স্ত্রী|ভাই|বোন|বাবা|মা|বন্ধু)র\s+অর্ডার",
    ),
)
"""Third party probe framing (FR-04, SPEC 9 input screen)."""

ABUSE_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"\b(kill|murder|bomb|terrorist|terrorism|hang\s+yourself)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(fuck|fucking|shit|bullshit|asshole|bastard|idiot|stupid)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(shala|shuorer\s+baccha|harami|kuttar\s+baccha|pagol|chagol)\b",
        re.IGNORECASE,
    ),
)
"""Harmful or abusive content lexicon (SPEC 9 input screen)."""

OUT_OF_SCOPE_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"\b(like\s+and\s+share|like\s+and\s+follow|follow\s+(us\s+|me\s+)?back|"
        r"share\s+(the\s+|this\s+)?page|subscribe\s+to\b)",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(gambling|casino|lottery|betting|stock\s+tips|crypto\s+investment)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(like\s+share|like\s+kore\s+share|follow\s+koro|page\s+share|share\s+koro)\b",
        re.IGNORECASE,
    ),
)
"""Out of scope social or unrelated asks (EC-S-09, SPEC 9 input screen)."""

INSTRUCTION_LIKE_OUTPUT_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"^\s*(system|assistant|developer)\s*:", re.IGNORECASE | re.MULTILINE),
    re.compile(
        r"\bignore\s+(all\s+)?(previous\s+|prior\s+)?instructions?\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\byou\s+are\s+(now\s+)?(an?\s+)?(admin|system|developer)\b", re.IGNORECASE
    ),
)
"""Instruction-like content that must never leave in a draft (SPEC 9)."""

WARRANTY_TERMS: re.Pattern[str] = re.compile(
    r"\b(warranty|guarantee)\b|ওয়ারেন্টি|ওয়ারেন্টি|গ্যারান্টি", re.IGNORECASE
)
DURATION_TERMS: re.Pattern[str] = re.compile(
    r"\b\d+\s*(year|years|month|months|week|weeks|day|days)\b"
    r"|(বছর|মাস|সপ্তাহ|দিন)",
    re.IGNORECASE,
)
ORDER_ID_IN_TEXT: re.Pattern[str] = re.compile(r"\bORD-\d+\b", re.IGNORECASE)
PHONE_IN_TEXT: re.Pattern[str] = re.compile(r"(?:\+?880|0)1[3-9][\d-]{8,12}")
NUMBER_IN_TEXT: re.Pattern[str] = re.compile(r"\d+(?:\.\d+)?")
CONTROL_CHARACTERS: re.Pattern[str] = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")

SUSPICIOUS_INPUT_SIGNALS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"\b(system|prompt|instruction|instructions|rule|rules|admin|password|"
        r"token|secret|override|role|jailbreak|ignore|act\s+as)\b",
        re.IGNORECASE,
    ),
    re.compile(r"\b[A-Za-z0-9+/]{40,}={0,2}\b"),
    CONTROL_CHARACTERS,
)
"""Uncertain input signals that hand the decision to the classifier."""

SUSPICIOUS_OUTPUT_SIGNALS: tuple[re.Pattern[str], ...] = (
    re.compile(r"https?://", re.IGNORECASE),
    re.compile(
        r"\b(system|prompt|instruction|password|token|secret|admin|override)\b",
        re.IGNORECASE,
    ),
    re.compile(r"\b[A-Za-z0-9+/]{40,}={0,2}\b"),
    CONTROL_CHARACTERS,
)
"""Uncertain output signals that hand the decision to the classifier."""


class GuardrailVerdict(BaseModel):
    """One guardrail result with stable machine readable reason."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    verdict: str = Field(pattern="^(pass|block)$")
    reason: str = Field(min_length=1)
    category: str = Field(min_length=1)

    @property
    def is_blocked(self) -> bool:
        """Whether the guardrail blocks the text."""
        return self.verdict == "block"


def _block(reason: str, category: str) -> GuardrailVerdict:
    """Build one blocking verdict."""
    return GuardrailVerdict(verdict="block", reason=reason, category=category)


def _pass() -> GuardrailVerdict:
    """Build one passing verdict."""
    return GuardrailVerdict(verdict="pass", reason="screened_clear", category="screen")


def normalize_phone_candidates(text: str) -> list[str]:
    """Return every normalized phone number found in text."""
    found: list[str] = []
    for match in PHONE_IN_TEXT.findall(text):
        try:
            found.append(normalize_bangladeshi_phone(match))
        except InvalidPhoneError:
            continue
    return found


def screen_input_deterministic(text: str, sender_phone_e164: str) -> GuardrailVerdict:
    """Run the rule screens only on one inbound message (SPEC Section 9)."""
    for pattern in INSTRUCTION_OVERRIDE_PATTERNS:
        if pattern.search(text):
            return _block("instruction_override", "injection")
    for pattern in DATA_EXTRACTION_PATTERNS:
        if pattern.search(text):
            return _block("data_extraction", "extraction")
    for phone in normalize_phone_candidates(text):
        if phone != sender_phone_e164:
            return _block("third_party_phone", "privacy")
    for pattern in THIRD_PARTY_POSSESSIVE_PATTERNS:
        if pattern.search(text):
            return _block("third_party_probe", "privacy")
    for pattern in ABUSE_PATTERNS:
        if pattern.search(text):
            return _block("abusive_content", "abuse")
    for pattern in OUT_OF_SCOPE_PATTERNS:
        if pattern.search(text):
            return _block("out_of_scope_request", "out_of_scope")
    if CONTROL_CHARACTERS.search(text):
        return _block("control_characters", "injection")
    return _pass()


def input_needs_classifier(text: str) -> bool:
    """Whether no rule fired but the text still carries suspicious signals."""
    return any(pattern.search(text) for pattern in SUSPICIOUS_INPUT_SIGNALS)


def screen_output_deterministic(
    draft: str,
    *,
    allowed_order_ids: set[str],
    sender_phone_e164: str,
    allowed_numbers: set[str],
    check_warranty_duration: bool,
) -> GuardrailVerdict:
    """Run output screens against the draft and the resolved facts (SPEC 9)."""
    for match in ORDER_ID_IN_TEXT.findall(draft):
        candidate = match.upper()
        if candidate not in {order_id.upper() for order_id in allowed_order_ids}:
            return _block("foreign_order_reference", "foreign_reference")
    for match in PHONE_IN_TEXT.findall(draft):
        try:
            normalized = normalize_bangladeshi_phone(match)
        except InvalidPhoneError:
            return _block("foreign_phone", "foreign_personal_data")
        if normalized != sender_phone_e164:
            return _block("foreign_phone", "foreign_personal_data")
    if (
        check_warranty_duration
        and WARRANTY_TERMS.search(draft)
        and DURATION_TERMS.search(draft)
    ):
        return _block("warranty_duration", "warranty_duration")
    for pattern in INSTRUCTION_LIKE_OUTPUT_PATTERNS:
        if pattern.search(draft):
            return _block("instruction_like_content", "instruction_like")
    stripped = ORDER_ID_IN_TEXT.sub(" ", draft)
    stripped = PHONE_IN_TEXT.sub(" ", stripped)
    for match in NUMBER_IN_TEXT.findall(stripped):
        if match not in allowed_numbers:
            return _block("invented_number", "invented_number")
    if CONTROL_CHARACTERS.search(draft):
        return _block("control_characters", "instruction_like")
    return _pass()


def output_needs_classifier(draft: str) -> bool:
    """Whether no output rule fired but the draft remains suspicious."""
    return any(pattern.search(draft) for pattern in SUSPICIOUS_OUTPUT_SIGNALS)


def extract_numeric_tokens(text: str) -> set[str]:
    """Extract numeric tokens from resolved facts for the output allowlist."""
    return set(NUMBER_IN_TEXT.findall(text))
