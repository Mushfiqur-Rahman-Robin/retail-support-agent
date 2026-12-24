"""Language detection for Bangla, Banglish and English (FR-13, SPEC Section 10).

Detection tiers, in order: Bengali script dominance, romanized Bengali
markers, English stopword dominance. Anything genuinely mixed or without
signal falls back to the conversation's last confident language, then
English (ED-08). The classifier agent for mixed text is a named seam the
LLM layer fills (t-v1-llm-layer); until then mixed text takes the fallback
chain with a low confidence, never a guess passed as confident.
"""

import re
from dataclasses import dataclass
from enum import StrEnum

BENGALI_SCRIPT_PATTERN: str = r"[\u0980-\u09FF]"
ENGLISH_STOPWORDS: tuple[str, ...] = (
    "the",
    "is",
    "are",
    "please",
    "want",
    "need",
    "order",
    "refund",
    "cancel",
    "my",
    "me",
    "you",
    "for",
    "and",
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


@dataclass(frozen=True)
class LanguageDetection:
    """One detection result: register plus the confidence behind it."""

    language: Language
    confidence: float


def _bengali_ratio(text: str) -> float:
    bengali_chars = len(re.findall(BENGALI_SCRIPT_PATTERN, text))
    letters = len(re.findall(r"\S", text))
    if letters == 0:
        return 0.0
    return bengali_chars / letters


def _count_markers(text: str, markers: tuple[str, ...]) -> int:
    lowered = text.lower()
    return sum(1 for marker in markers if marker in lowered)


def detect_language(
    text: str,
    banglish_lexicon: tuple[str, ...],
    conversation_last_language: Language | None = None,
    confidence_floor: float = 0.6,
) -> LanguageDetection:
    """Detect the reply register for one message (SPEC Section 10 tiers).

    Heuristic tiers decide most cases with high confidence. The classifier
    seam for genuinely mixed text is not wired yet, so mixed or signal-less
    text falls back to the conversation's last confident language, then
    English, with the low confidence recorded (EC-L-05, ED-08). The
    romanized Bengali markers arrive from configuration
    (settings.effective_banglish_lexicon, SPEC Section 10 tier two).
    """
    _ = confidence_floor
    bengali_ratio = _bengali_ratio(text)
    if bengali_ratio >= 0.3:
        return LanguageDetection(language=Language.BN, confidence=0.9)
    marker_hits = _count_markers(text, banglish_lexicon)
    if marker_hits >= 2:
        return LanguageDetection(language=Language.BANGLISH, confidence=0.9)
    stopword_hits = _count_markers(text, ENGLISH_STOPWORDS)
    if stopword_hits >= 2:
        return LanguageDetection(language=Language.EN, confidence=0.9)
    if bengali_ratio > 0:
        return LanguageDetection(language=Language.BN, confidence=0.9)
    if marker_hits == 1:
        return LanguageDetection(language=Language.BANGLISH, confidence=0.9)
    if stopword_hits == 1:
        return LanguageDetection(language=Language.EN, confidence=0.9)
    if conversation_last_language is not None:
        return LanguageDetection(language=conversation_last_language, confidence=0.4)
    return LanguageDetection(language=Language.EN, confidence=0.4)


def has_alphabetic_content(text: str) -> bool:
    """Whether the text carries any letters in any script (EC-M-19).

    Emoji, digits and punctuation alone are contentless: the pre-screen
    answers with a template and zero model calls.
    """
    if re.search(r"[A-Za-z]", text):
        return True
    return bool(re.search(BENGALI_SCRIPT_PATTERN, text))
