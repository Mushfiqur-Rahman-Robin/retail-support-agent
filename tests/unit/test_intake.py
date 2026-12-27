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

    @pytest.mark.parametrize(
        "content",
        [
            {"text": "hello"},
            {"voice_ref": "voice-reference"},
            {"image_ref": "image-reference"},
            {"text": "hello", "image_ref": "image-reference"},
            {"text": "hello", "voice_ref": "voice-reference"},
            {"voice_ref": "voice-reference", "image_ref": "image-reference"},
            {
                "text": "hello",
                "voice_ref": "voice-reference",
                "image_ref": "image-reference",
            },
        ],
    )
    def test_every_supported_content_combination_parses(
        self, content: dict[str, str]
    ) -> None:
        event = WebhookEventIn.model_validate(
            {
                "event_id": "e-combo",
                "tenant": "aurora",
                "from": "+8801711000001",
                "seq": 1,
                "sent_at": "2026-12-21T10:00:00+06:00",
                **content,
            }
        )
        assert event.event_id == "e-combo"

    @pytest.mark.parametrize(
        "content",
        [{}, {"text": "   "}, {"text": "\n\t"}],
    )
    def test_empty_content_is_rejected(self, content: dict[str, str]) -> None:
        with pytest.raises(ValidationError):
            WebhookEventIn.model_validate(
                {
                    "event_id": "e-empty",
                    "tenant": "aurora",
                    "from": "+8801711000001",
                    "seq": 1,
                    "sent_at": "2026-12-21T10:00:00+06:00",
                    **content,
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
            "image-received",
            "refusal",
            "error",
            "not-found",
            "unknown-status",
            "clarify",
            "handover-confirm",
            "photo-cannot-provide",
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


class TestStrictEnvelopeTypes:
    @pytest.mark.parametrize("seq_value", ["1", 1.0, True])
    def test_seq_must_be_a_strict_positive_integer(self, seq_value: object) -> None:
        with pytest.raises(ValidationError):
            WebhookEventIn.model_validate(
                {
                    "event_id": "e01",
                    "tenant": "aurora",
                    "from": "+8801711000001",
                    "seq": seq_value,
                    "sent_at": "2026-12-21T10:00:00+06:00",
                    "text": "hello",
                }
            )


class TestMixedLanguageUncertainty:
    def test_mixed_script_text_returns_below_floor_confidence(self) -> None:
        detection = detect_language("hello my order আ", BUILTIN_LEXICON)
        assert detection.confidence < 0.6

    def test_single_marker_hit_is_not_confident(self) -> None:
        detection = detect_language("amar order hello", BUILTIN_LEXICON)
        assert detection.confidence < 0.6

    def test_competing_marker_and_stopword_signals_are_uncertain(self) -> None:
        detection = detect_language("please cancel my order amar chai", BUILTIN_LEXICON)
        assert detection.confidence < 0.6

    def test_confident_banglish_when_markers_dominate(self) -> None:
        detection = detect_language(
            "amar order kemon ache kothay lagbe", BUILTIN_LEXICON
        )
        assert detection.language is Language.BANGLISH
        assert detection.confidence >= 0.6


class TestLocalizedUnknownStatusFallback:
    @pytest.mark.parametrize(
        ("language", "expected"),
        [
            ("en", "could not verify"),
            ("bn", "নিশ্চিত করতে পারছি না"),
            ("banglish", "nishchit korte parchhi na"),
        ],
    )
    def test_quarantined_facts_reply_uses_localized_template(
        self, language: str, expected: str
    ) -> None:
        from datetime import date
        from types import SimpleNamespace
        from typing import cast

        from src.agents.handlers.lookup import order_facts_reply
        from src.domain.ingestion import CleaningReason, QualityFlags
        from src.infrastructure.orders_repository import OwnedOrder

        order = cast(
            OwnedOrder,
            SimpleNamespace(
                order_id="ORD-1",
                tenant_code="aurora",
                phone_e164="+8801711000001",
                item="Kurti",
                qty=1,
                total_bdt=500,
                order_date=date(2026, 12, 20),
                status="unknown",
                payment_method="bkash",
                address=None,
                quality_flags=QualityFlags(
                    quarantine_reason=CleaningReason.MISSING_STATUS
                ),
            ),
        )
        reply = order_facts_reply(order, language)
        assert expected in reply
