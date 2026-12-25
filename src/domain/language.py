"""Language detection for Bangla, Banglish and English (FR-13, SPEC Section 10).

Detection tiers, in order: dominant Bengali script, romanized Bengali
markers, English stopwords. Anything genuinely mixed or without confident
signal falls back to the conversation's last confident language, then
English (ED-08), with a below-floor confidence so the classifier agent can
decide the register. Numbers, emoji and punctuation carry no language signal.
"""

import re
from dataclasses import dataclass
from enum import StrEnum

BENGALI_SCRIPT_PATTERN: str = r"[\u0980-\u09FF]"
LATIN_WORD_PATTERN: str = r"[A-Za-z]+"
ENGLISH_STOPWORDS: tuple[str, ...] = (
    "a",
    "an",
    "of",
    "to",
    "in",
    "on",
    "at",
    "for",
    "from",
    "with",
    "and",
    "or",
    "but",
    "be",
    "is",
    "are",
    "do",
    "does",
    "did",
    "the",
    "please",
    "want",
    "need",
    "order",
    "refund",
    "cancel",
    "my",
    "me",
    "you",
    "how",
    "when",
    "what",
    "where",
    "can",
    "could",
    "would",
    "status",
    "change",
    "address",
    "delivered",
    "shipped",
)


class Language(StrEnum):
    """The three reply registers (FR-13)."""

    BN = "bn"
    BANGLISH = "banglish"
    EN = "en"


DOMINANT_BENGALI_RATIO: float = 0.3
"""Bengali script share at or above which tier one fires (SPEC 10)."""

MIN_TIER_HITS: int = 2
"""Marker hits at or above which a heuristic tier fires (SPEC 10 tiers two and three)."""

TIER_CONFIDENCE: float = 0.9
"""Confidence of a confident tier decision (SPEC 10: confident detection wins)."""

FALLBACK_CONFIDENCE: float = 0.4
"""Confidence of the fallback chain result (below the floor, ED-08)."""


@dataclass(frozen=True)
class LanguageDetection:
    """One detection result: register plus the confidence behind it."""

    language: Language
    confidence: float


def _bengali_ratio(text: str) -> float:
    """Bengali script characters divided by all non-whitespace characters."""
    bengali_chars = len(re.findall(BENGALI_SCRIPT_PATTERN, text))
    visible_chars = len(re.findall(r"\S", text))
    if visible_chars == 0:
        return 0.0
    return bengali_chars / visible_chars


def _word_tokens(text: str) -> set[str]:
    """Latin word tokens used for lexicon and stopword matching."""
    return {token.lower() for token in re.findall(LATIN_WORD_PATTERN, text)}


def _fallback_detection(
    conversation_last_language: Language | None,
) -> LanguageDetection:
    """Return the ED-08 fallback chain with a below-floor confidence."""
    return LanguageDetection(
        language=conversation_last_language or Language.EN,
        confidence=FALLBACK_CONFIDENCE,
    )


def detect_language(
    text: str,
    banglish_lexicon: tuple[str, ...],
    conversation_last_language: Language | None = None,
) -> LanguageDetection:
    """Detect the reply register for one message (SPEC Section 10 tiers).

    Confident tiers return high confidence. Genuinely mixed script text,
    single-marker ambiguity and no-signal text return a below-floor
    confidence carrying the ED-08 fallback chain, so the classifier agent
    receives them (SPEC 10 tier four) while child tasks keep a deterministic
    default. The romanized Bengali markers arrive from configuration
    (settings.effective_banglish_lexicon).
    """
    bengali_ratio = _bengali_ratio(text)
    has_bengali = bengali_ratio > 0
    has_latin = bool(re.search(LATIN_WORD_PATTERN, text))
    if bengali_ratio >= DOMINANT_BENGALI_RATIO:
        return LanguageDetection(language=Language.BN, confidence=TIER_CONFIDENCE)
    if has_bengali and has_latin:
        # Mixed scripts are genuinely uncertain: the classifier decides
        # (SPEC 10 tier four), never a high-confidence guess.
        return _fallback_detection(conversation_last_language)
    if has_bengali and not has_latin:
        return LanguageDetection(language=Language.BN, confidence=TIER_CONFIDENCE)
    tokens = _word_tokens(text)
    marker_hits = len(tokens & {marker.lower() for marker in banglish_lexicon})
    stopword_hits = len(tokens & set(ENGLISH_STOPWORDS))
    if marker_hits >= MIN_TIER_HITS and stopword_hits >= MIN_TIER_HITS:
        # Competing confident-level signals are genuinely mixed: let the
        # classifier decide instead of guessing a register.
        return _fallback_detection(conversation_last_language)
    if marker_hits >= MIN_TIER_HITS:
        return LanguageDetection(language=Language.BANGLISH, confidence=TIER_CONFIDENCE)
    if stopword_hits >= MIN_TIER_HITS:
        return LanguageDetection(language=Language.EN, confidence=TIER_CONFIDENCE)
    # Single signals or competing markers are uncertain: fallback chain,
    # below floor, classifier decides.
    return _fallback_detection(conversation_last_language)


def has_alphabetic_content(text: str) -> bool:
    """Whether the text carries any letters in any script (EC-M-19).

    Emoji, digits and punctuation alone are contentless: the pre-screen
    answers with a template and zero model calls.
    """
    if re.search(LATIN_WORD_PATTERN, text):
        return True
    return bool(re.search(BENGALI_SCRIPT_PATTERN, text))
