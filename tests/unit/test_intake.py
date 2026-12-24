"""Unit tests for the intake pure pieces (WEB-1).

Envelope normalization, language tiers, the contentless pre-screen,
templates in all three registers, and the deterministic confirmation match.
No database, no network.
"""

import pytest
from pydantic import ValidationError

from src.api.schemas import WebhookEventIn
from src.domain.confirmation import (
    PendingQuote,
    build_confirmation_quote,
    is_affirmative,
)
from src.domain.language import Language, detect_language, has_alphabetic_content
from src.domain.templates import render_template

BUILTIN_LEXICON: tuple[str, ...] = (
    "amar",
    "apnar",
    "kothay",
    "lagbe",
    "chai",
    "ferot",
    "chhera",
    "kemon",
    "achen",
    "kivabe",
    "koto",
    "dorkar",
    "hobe",
    "keno",
)


class TestEnvelopeParsing:
    def test_valid_envelope_parses_with_extras_tolerated(self) -> None:
        event = WebhookEventIn.model_validate(
            {
                "event_id": "e01",
                "tenant": "aurora",
                "from": "+8801711000001",
                "seq": 1,
                "sent_at": "2026-12-21T10:00:00+06:00",
                "text": "Amar saree ta te ekta chhera ache",
                "channel_extra": "ignored",
            }
        )
        assert event.event_id == "e01"
        assert event.seq == 1

    def test_missing_required_field_rejected(self) -> None:
        with pytest.raises(ValidationError):
            WebhookEventIn.model_validate(
                {
                    "tenant": "aurora",
                    "from": "+8801711000001",
                    "seq": 1,
                    "sent_at": "2026-12-21T10:00:00+06:00",
                    "text": "hello",
                }
            )

    def test_non_positive_seq_rejected(self) -> None:
        with pytest.raises(ValidationError):
            WebhookEventIn.model_validate(
                {
                    "event_id": "e01",
                    "tenant": "aurora",
                    "from": "+8801711000001",
                    "seq": 0,
                    "sent_at": "2026-12-21T10:00:00+06:00",
                    "text": "hello",
                }
            )

    def test_event_id_length_capped_at_64(self) -> None:
        with pytest.raises(ValidationError):
            WebhookEventIn.model_validate(
                {
                    "event_id": "x" * 65,
                    "tenant": "aurora",
                    "from": "+8801711000001",
                    "seq": 1,
                    "sent_at": "2026-12-21T10:00:00+06:00",
                    "text": "hello",
                }
            )


class TestLanguageTiers:
    def test_bengali_script_detects_bn(self) -> None:
        detection = detect_language("আমার অর্ডারের স্ট্যাটাস জানতে চাই", BUILTIN_LEXICON)
        assert detection.language is Language.BN
        assert detection.confidence >= 0.6

    def test_banglish_markers_detect_banglish(self) -> None:
        detection = detect_language(
            "amar saree ta te ekta chhera ache, taka ferot chai", BUILTIN_LEXICON
        )
        assert detection.language is Language.BANGLISH
        assert detection.confidence >= 0.6

    def test_english_stopwords_detect_en(self) -> None:
        detection = detect_language(
            "please cancel my order, I want a refund", BUILTIN_LEXICON
        )
        assert detection.language is Language.EN
        assert detection.confidence >= 0.6

    def test_no_signal_falls_back_to_last_confident_language(self) -> None:
        detection = detect_language(
            "??? 123", BUILTIN_LEXICON, conversation_last_language=Language.BANGLISH
        )
        assert detection.language is Language.BANGLISH
        assert detection.confidence < 0.6

    def test_no_signal_without_history_falls_back_to_en(self) -> None:
        detection = detect_language("??? 123", BUILTIN_LEXICON)
        assert detection.language is Language.EN
        assert detection.confidence < 0.6


class TestContentlessPreScreen:
    def test_emoji_only_has_no_alphabetic_content(self) -> None:
        assert not has_alphabetic_content("🙂 🙂 👍")

    def test_digits_and_punctuation_have_no_alphabetic_content(self) -> None:
        assert not has_alphabetic_content("12345 !!! ???")

    def test_latin_letters_have_content(self) -> None:
        assert has_alphabetic_content("hello")

    def test_bengali_letters_have_content(self) -> None:
        assert has_alphabetic_content("আমার")


class TestTemplates:
    def test_all_kinds_render_in_all_registers(self) -> None:
        for kind in (
            "polite-prompt",
            "refusal",
            "error",
            "not-found",
            "unknown-status",
            "clarify",
            "handover-confirm",
            "confirmation-quote",
        ):
            for language in Language:
                rendered = render_template(
                    kind,
                    language,
                    action_summary="refund 500 BDT for order ORD-1 (kurti)",
                )
                assert rendered.strip()
                assert "{" not in rendered

    def test_unknown_kind_fails_loudly(self) -> None:
        with pytest.raises(ValueError):
            render_template("nonexistent", Language.EN)

    def test_registers_are_distinct(self) -> None:
        bn = render_template("clarify", Language.BN)
        banglish = render_template("clarify", Language.BANGLISH)
        en = render_template("clarify", Language.EN)
        assert bn != en
        assert banglish != en


class TestConfirmationMatch:
    def test_exact_affirmative_tokens_match(self) -> None:
        tokens = ("yes", "y", "confirm")
        assert is_affirmative("yes", tokens)
        assert is_affirmative(" YES ", tokens)
        assert is_affirmative("Y", tokens)

    def test_anything_else_declines(self) -> None:
        tokens = ("yes", "y", "confirm")
        assert not is_affirmative("yes please", tokens)
        assert not is_affirmative("yesss", tokens)
        assert not is_affirmative("ok", tokens)
        assert not is_affirmative("no", tokens)

    def test_quote_renders_in_language_with_summary(self) -> None:
        quote = PendingQuote(
            action_type="cancel",
            order_id="ORD-1",
            item="Denim jacket",
            idempotency_key="idem-1",
        )
        banglish_quote = build_confirmation_quote(quote, Language.BANGLISH)
        assert "order ORD-1 (Denim jacket) cancel" in banglish_quote
        assert "yes" in banglish_quote.lower()
        assert "batil kora jabe na" in banglish_quote

    def test_quote_localizes_per_register(self) -> None:
        quote = PendingQuote(
            action_type="cancel",
            order_id="ORD-1",
            item="Denim jacket",
            idempotency_key="idem-1",
        )
        bn_quote = build_confirmation_quote(quote, Language.BN)
        en_quote = build_confirmation_quote(quote, Language.EN)
        assert "অর্ডার ORD-1" in bn_quote
        assert "cancel order ORD-1 (Denim jacket)" in en_quote
