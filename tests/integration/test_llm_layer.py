"""LLM layer tests: chain, repair, cost math, budget, embeddings (LLM-1).

Fake httpx transports drive the adapters deterministically; the real
provider smoke test is marked integration and only runs when a key exists.
No test ever imports a provider SDK (ED-21).
"""

import asyncio
import json
import os
from decimal import Decimal

import httpx
import pytest
from pydantic import BaseModel, ConfigDict

from src.composition import build_provider_pair
from src.config import Settings
from src.domain.failure_seam import failure_seam_session
from src.domain.ports import (
    AllProvidersDownError,
    ChatMessage,
    InvalidOutputError,
    ProviderError,
    ProviderTimeoutError,
    TokenBudgetExceededError,
)
from src.llm import embeddings_adapter as embeddings_module
from src.llm import gemini_adapter as gemini_module
from src.llm import openrouter_adapter as openrouter_module
from src.llm.client import LlmClient
from src.llm.embeddings_adapter import GeminiEmbeddingsAdapter
from src.llm.gemini_adapter import GeminiAdapter
from src.llm.openrouter_adapter import OpenRouterAdapter
from src.llm.provider_schemas import OpenRouterCompletionResponse
from src.observability import build_kpi_record, telemetry_session

pytestmark = pytest.mark.integration

BASE_ENVIRONMENT: dict[str, str] = {
    "POSTGRES_USER": "rsa",
    "POSTGRES_PASSWORD": "integration-placeholder-password",
    "POSTGRES_DB": "retail_support",
    "POSTGRES_HOST": "localhost",
    "POSTGRES_PORT": "5434",
    "REDIS_URL": "",
    "DEFAULT_LLM_PROVIDER": "openrouter",
    "OPENROUTER_API_KEY": "integration-placeholder-key",
    "OPENROUTER_FALLBACK_API_KEY": "integration-placeholder-key",
    "OPENROUTER_MODEL": "google/gemini-2.5-flash-lite",
    "GEMINI_API_KEY": "integration-placeholder-key",
    "GEMINI_MODEL": "gemini-3.1-flash-lite",
    "STAFF_SESSION_SECRET": "integration-placeholder-signing-secret",
}


def _settings() -> Settings:
    return Settings(_env_file=None)


class _Rating(BaseModel):
    """A minimal structured output model for the tests."""

    model_config = ConfigDict(extra="forbid")

    score: int


def _openrouter_body(
    text: str, prompt_tokens: int = 10, cached: int = 0
) -> dict[str, object]:
    return {
        "choices": [{"message": {"role": "assistant", "content": text}}],
        "usage": {
            "prompt_tokens": prompt_tokens,
            "completion_tokens": 5,
            "prompt_tokens_details": {"cached_tokens": cached},
        },
    }


def _transport(
    openrouter_responses: list[httpx.Response],
    gemini_responses: list[httpx.Response] | None = None,
) -> httpx.MockTransport:
    """A transport that plays scripted responses per provider endpoint."""
    openrouter_queue = list(openrouter_responses)
    gemini_queue = list(gemini_responses or [])

    def handler(request: httpx.Request) -> httpx.Response:
        if "openrouter.ai" in str(request.url):
            if openrouter_queue:
                return openrouter_queue.pop(0)
            return httpx.Response(500, json={"error": "exhausted"})
        if gemini_queue:
            return gemini_queue.pop(0)
        return httpx.Response(500, json={"error": "exhausted"})

    return httpx.MockTransport(handler)


def _json_response(text: str, prompt_tokens: int = 10) -> httpx.Response:
    return httpx.Response(200, json=_openrouter_body(text, prompt_tokens))


class _RecordingUsage:
    """A fake usage recorder capturing rows for assertions."""

    def __init__(self) -> None:
        self.rows: list[tuple[str, str, Decimal, str]] = []

    async def record_usage(
        self,
        result: object,
        prompt_version: str,
        cost_usd: Decimal,
        outcome: str,
        decision_id: int | None = None,
    ) -> None:
        _ = decision_id
        self.rows.append((result.model, prompt_version, cost_usd, outcome))  # type: ignore[attr-defined]


class TestFallbackChain:
    async def test_primary_failure_falls_back_to_gemini(self) -> None:
        settings = _settings()
        transport = _transport(
            [httpx.Response(429, json={"error": "rate limited"})],
            [_gemini_response('{"score": 7}')],
        )
        client = httpx.AsyncClient(transport=transport)
        chain = LlmClient(
            OpenRouterAdapter(settings, client),
            GeminiAdapter(settings, client),
            settings,
        )
        parsed, result = await chain.complete_structured(
            "lang-detector",
            "v1",
            (ChatMessage(role="user", content="hi"),),
            _Rating,
        )
        assert parsed.score == 7
        assert result.provider == "gemini"
        await client.aclose()

    async def test_primary_down_seam_still_calls_fallback_provider(self) -> None:
        settings = _settings()
        requested: list[str] = []

        def handler(request: httpx.Request) -> httpx.Response:
            requested.append(str(request.url))
            if "openrouter.ai" in str(request.url):
                raise AssertionError("primary seam must skip the primary call")
            return _gemini_response('{"score": 9}')

        client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        chain = LlmClient(
            OpenRouterAdapter(settings, client),
            GeminiAdapter(settings, client),
            settings,
        )
        with failure_seam_session("llm_primary_down"):
            parsed, result = await chain.complete_structured(
                "lang-detector",
                "v1",
                (ChatMessage(role="user", content="hi"),),
                _Rating,
            )
        assert parsed.score == 9
        assert result.provider == "gemini"
        assert requested and all("openrouter" not in url for url in requested)
        await client.aclose()

    async def test_both_providers_down_raises_typed_error(self) -> None:
        settings = _settings()
        transport = _transport(
            [httpx.Response(500, json={"error": "down"})],
            [httpx.Response(500, json={"error": "down"})],
        )
        client = httpx.AsyncClient(transport=transport)
        chain = LlmClient(
            OpenRouterAdapter(settings, client),
            GeminiAdapter(settings, client),
            settings,
        )
        with pytest.raises(AllProvidersDownError):
            await chain.complete_structured(
                "lang-detector",
                "v1",
                (ChatMessage(role="user", content="hi"),),
                _Rating,
            )
        await client.aclose()

    async def test_malformed_primary_response_falls_back_to_gemini(self) -> None:
        settings = _settings()
        transport = _transport(
            [httpx.Response(200, content=b"not-json")],
            [_gemini_response('{"score": 7}')],
        )
        client = httpx.AsyncClient(transport=transport)
        chain = LlmClient(
            OpenRouterAdapter(settings, client),
            GeminiAdapter(settings, client),
            settings,
        )
        parsed, result = await chain.complete_structured(
            "lang-detector",
            "v1",
            (ChatMessage(role="user", content="hi"),),
            _Rating,
        )
        assert parsed.score == 7
        assert result.provider == "gemini"
        await client.aclose()

    async def test_malformed_both_providers_raises_typed_error(self) -> None:
        settings = _settings()
        transport = _transport(
            [httpx.Response(200, content=b"not-json")],
            [httpx.Response(200, content=b"still-not-json")],
        )
        client = httpx.AsyncClient(transport=transport)
        chain = LlmClient(
            OpenRouterAdapter(settings, client),
            GeminiAdapter(settings, client),
            settings,
        )
        with pytest.raises(AllProvidersDownError):
            await chain.complete_structured(
                "lang-detector",
                "v1",
                (ChatMessage(role="user", content="hi"),),
                _Rating,
            )
        await client.aclose()


def _gemini_response(text: str) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "candidates": [{"content": {"parts": [{"text": text}]}}],
            "usageMetadata": {
                "promptTokenCount": 10,
                "candidatesTokenCount": 5,
                "cachedContentTokenCount": 0,
            },
        },
    )


class TestStructuredOutputRepair:
    async def test_invalid_output_is_repaired_once(self) -> None:
        settings = _settings()
        transport = _transport(
            [_json_response("this is not json"), _json_response('{"score": 3}')]
        )
        client = httpx.AsyncClient(transport=transport)
        chain = LlmClient(
            OpenRouterAdapter(settings, client),
            GeminiAdapter(settings, client),
            settings,
        )
        parsed, _ = await chain.complete_structured(
            "lang-detector",
            "v1",
            (ChatMessage(role="user", content="hi"),),
            _Rating,
        )
        assert parsed.score == 3
        await client.aclose()

    async def test_double_failure_raises_invalid_output(self) -> None:
        settings = _settings()
        transport = _transport([_json_response("nope"), _json_response("still nope")])
        client = httpx.AsyncClient(transport=transport)
        chain = LlmClient(
            OpenRouterAdapter(settings, client),
            GeminiAdapter(settings, client),
            settings,
        )
        with pytest.raises(InvalidOutputError):
            await chain.complete_structured(
                "lang-detector",
                "v1",
                (ChatMessage(role="user", content="hi"),),
                _Rating,
            )
        await client.aclose()


class TestCostAccounting:
    async def test_usage_records_the_decimal_cost(self) -> None:
        settings = _settings()
        recorder = _RecordingUsage()
        # 1000 prompt tokens (uncached) + 5 completion at 0.10/0.01/0.40:
        # (1000*0.10 + 0*0.01 + 5*0.40) / 1M = 0.000102
        transport = _transport([_json_response('{"score": 7}', prompt_tokens=1000)])
        client = httpx.AsyncClient(transport=transport)
        chain = LlmClient(
            OpenRouterAdapter(settings, client),
            GeminiAdapter(settings, client),
            settings,
            recorder,
        )
        await chain.complete_structured(
            "lang-detector",
            "v1",
            (ChatMessage(role="user", content="hi"),),
            _Rating,
        )
        assert len(recorder.rows) == 1
        model, version, cost, outcome = recorder.rows[0]
        assert model == "google/gemini-2.5-flash-lite"
        assert version == "v1"
        assert cost == Decimal("0.000102")
        assert outcome == "succeeded"
        await client.aclose()


class TestTokenBudget:
    async def test_budget_breach_degrades_typed(self) -> None:
        settings = _settings()
        transport = _transport([_json_response("ok", prompt_tokens=4000)])
        client = httpx.AsyncClient(transport=transport)
        chain = LlmClient(
            OpenRouterAdapter(settings, client),
            GeminiAdapter(settings, client),
            settings,
        )
        with pytest.raises(TokenBudgetExceededError):
            await chain.complete_structured(
                "lang-detector",
                "v1",
                (ChatMessage(role="user", content="hi"),),
                _Rating,
            )
        await client.aclose()

    async def test_per_message_budget_is_isolated_between_concurrent_tasks(
        self,
    ) -> None:
        settings = _settings()
        transport = _transport(
            [
                _json_response('{"score": 1}', prompt_tokens=3000),
                _json_response('{"score": 2}', prompt_tokens=3000),
            ]
        )
        client = httpx.AsyncClient(transport=transport)
        chain = LlmClient(
            OpenRouterAdapter(settings, client),
            GeminiAdapter(settings, client),
            settings,
        )

        async def run_one() -> int:
            chain.reset_budget()
            parsed, _ = await chain.complete_structured(
                "lang-detector",
                "v1",
                (ChatMessage(role="user", content="hi"),),
                _Rating,
            )
            return parsed.score

        results = await asyncio.gather(run_one(), run_one())
        assert sorted(results) == [1, 2]
        await client.aclose()


class TestFailureTelemetry:
    async def test_failed_provider_calls_record_retry_counts_in_telemetry(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(openrouter_module, "RETRY_BACKOFF_SECONDS", 0.0)
        monkeypatch.setattr(gemini_module, "RETRY_BACKOFF_SECONDS", 0.0)
        settings = _settings()
        transport = _transport(
            [httpx.Response(429, json={"error": "rate limited"}) for _ in range(3)],
            [httpx.Response(429, json={"error": "rate limited"}) for _ in range(3)],
        )
        client = httpx.AsyncClient(transport=transport)
        chain = LlmClient(
            OpenRouterAdapter(settings, client),
            GeminiAdapter(settings, client),
            settings,
        )
        with (
            telemetry_session("openrouter") as telemetry,
            pytest.raises(AllProvidersDownError),
        ):
            await chain.complete_structured(
                "lang-detector",
                "v1",
                (ChatMessage(role="user", content="hi"),),
                _Rating,
            )
        assert len(telemetry.usage_records) == 2
        assert [record.retry_count for record in telemetry.usage_records] == [2, 2]
        assert [record.outcome for record in telemetry.usage_records] == [
            "failed",
            "failed",
        ]
        record = build_kpi_record(
            event_id=1,
            tenant_code="aurora",
            language="en",
            intent="none",
            outcome="error",
            telemetry=telemetry,
        )
        assert record.retries == 4
        assert record.provider_calls == 2
        await client.aclose()

    async def test_invalid_output_marks_usage_outcome(self) -> None:
        settings = _settings()
        transport = _transport(
            [_json_response("not json"), _json_response("still not json")]
        )
        client = httpx.AsyncClient(transport=transport)
        chain = LlmClient(
            OpenRouterAdapter(settings, client),
            GeminiAdapter(settings, client),
            settings,
        )
        with (
            telemetry_session("openrouter") as telemetry,
            pytest.raises(InvalidOutputError),
        ):
            await chain.complete_structured(
                "lang-detector",
                "v1",
                (ChatMessage(role="user", content="hi"),),
                _Rating,
            )
        assert [record.outcome for record in telemetry.usage_records] == [
            "invalid_output",
            "invalid_output",
        ]
        await client.aclose()

    async def test_provider_timeout_marks_usage_outcome(self) -> None:
        settings = _settings()

        def handler(request: httpx.Request) -> httpx.Response:
            _ = request
            raise httpx.ReadTimeout("slow")

        client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        chain = LlmClient(
            OpenRouterAdapter(settings, client),
            GeminiAdapter(settings, client),
            settings,
        )
        with (
            telemetry_session("openrouter") as telemetry,
            pytest.raises(AllProvidersDownError),
        ):
            await chain.complete_structured(
                "lang-detector",
                "v1",
                (ChatMessage(role="user", content="hi"),),
                _Rating,
            )
        assert [record.outcome for record in telemetry.usage_records] == [
            "timeout",
            "timeout",
        ]
        await client.aclose()


class TestProviderSelection:
    async def test_provider_pair_follows_configured_default(self) -> None:
        client = httpx.AsyncClient()
        settings_openrouter = _settings()
        primary, fallback = build_provider_pair(settings_openrouter, client)
        assert isinstance(primary, OpenRouterAdapter)
        assert isinstance(fallback, GeminiAdapter)
        settings_gemini = Settings(_env_file=None, default_llm_provider="gemini")
        primary_gemini, fallback_gemini = build_provider_pair(settings_gemini, client)
        assert isinstance(primary_gemini, GeminiAdapter)
        assert isinstance(fallback_gemini, OpenRouterAdapter)
        await client.aclose()


class TestOpenRouterCredentialFallback:
    async def test_primary_quota_error_rotates_to_fallback_key(self) -> None:
        settings = Settings(
            _env_file=None,
            openrouter_api_key="primary-key-placeholder",  # pragma: allowlist secret
            openrouter_fallback_api_key="fallback-key-placeholder",  # pragma: allowlist secret
        )
        seen_auth: list[str | None] = []

        def handler(request: httpx.Request) -> httpx.Response:
            seen_auth.append(request.headers.get("authorization"))
            if len(seen_auth) == 1:
                return httpx.Response(402, json={"error": "insufficient credits"})
            return _json_response('{"score": 8}')

        client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        adapter = OpenRouterAdapter(settings, client)
        result = await adapter.complete(
            (ChatMessage(role="user", content="hi"),),
            "lang-detector",
            output_schema={"type": "object"},
        )
        assert result.text == '{"score": 8}'
        assert result.provider == "openrouter"
        assert result.retry_count == 1
        assert seen_auth == [
            "Bearer primary-key-placeholder",
            "Bearer fallback-key-placeholder",
        ]
        await client.aclose()

    async def test_primary_success_never_touches_fallback_key(self) -> None:
        settings = Settings(
            _env_file=None,
            openrouter_api_key="primary-key-placeholder",  # pragma: allowlist secret
            openrouter_fallback_api_key="fallback-key-placeholder",  # pragma: allowlist secret
        )
        seen_auth: list[str | None] = []

        def handler(request: httpx.Request) -> httpx.Response:
            seen_auth.append(request.headers.get("authorization"))
            return _json_response('{"score": 5}')

        client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        adapter = OpenRouterAdapter(settings, client)
        result = await adapter.complete(
            (ChatMessage(role="user", content="hi"),),
            "lang-detector",
        )
        assert result.retry_count == 0
        assert seen_auth == ["Bearer primary-key-placeholder"]
        await client.aclose()

    async def test_fallback_only_key_is_used_when_primary_is_absent(self) -> None:
        settings = Settings(
            _env_file=None,
            openrouter_api_key="",
            openrouter_fallback_api_key="fallback-key-placeholder",  # pragma: allowlist secret
        )
        seen_auth: list[str | None] = []

        def handler(request: httpx.Request) -> httpx.Response:
            seen_auth.append(request.headers.get("authorization"))
            return _json_response('{"score": 4}')

        client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        adapter = OpenRouterAdapter(settings, client)
        result = await adapter.complete(
            (ChatMessage(role="user", content="hi"),),
            "lang-detector",
        )
        assert result.text == '{"score": 4}'
        assert seen_auth == ["Bearer fallback-key-placeholder"]
        await client.aclose()

    async def test_retryable_errors_never_rotate_to_the_fallback_key(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(openrouter_module, "RETRY_BACKOFF_SECONDS", 0.0)
        settings = Settings(
            _env_file=None,
            openrouter_api_key="primary-key-placeholder",  # pragma: allowlist secret
            openrouter_fallback_api_key="fallback-key-placeholder",  # pragma: allowlist secret
        )
        seen_auth: list[str | None] = []

        def handler(request: httpx.Request) -> httpx.Response:
            seen_auth.append(request.headers.get("authorization"))
            return httpx.Response(429, json={"error": "rate limited"})

        client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        adapter = OpenRouterAdapter(settings, client)
        with pytest.raises(ProviderError) as error_info:
            await adapter.complete(
                (ChatMessage(role="user", content="hi"),),
                "lang-detector",
            )
        assert error_info.value.retry_count == 2
        assert seen_auth == ["Bearer primary-key-placeholder"] * 3
        await client.aclose()

    async def test_bad_request_never_rotates_to_the_fallback_key(self) -> None:
        settings = Settings(
            _env_file=None,
            openrouter_api_key="primary-key-placeholder",  # pragma: allowlist secret
            openrouter_fallback_api_key="fallback-key-placeholder",  # pragma: allowlist secret
        )
        seen_auth: list[str | None] = []

        def handler(request: httpx.Request) -> httpx.Response:
            seen_auth.append(request.headers.get("authorization"))
            return httpx.Response(400, json={"error": "bad request"})

        client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        adapter = OpenRouterAdapter(settings, client)
        with pytest.raises(ProviderError) as error_info:
            await adapter.complete(
                (ChatMessage(role="user", content="hi"),),
                "lang-detector",
            )
        assert error_info.value.retry_count == 0
        assert seen_auth == ["Bearer primary-key-placeholder"]
        await client.aclose()

    async def test_rotation_stays_bounded_when_both_keys_fail(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(openrouter_module, "RETRY_BACKOFF_SECONDS", 0.0)
        settings = Settings(
            _env_file=None,
            openrouter_api_key="primary-key-placeholder",  # pragma: allowlist secret
            openrouter_fallback_api_key="fallback-key-placeholder",  # pragma: allowlist secret
        )
        calls = 0

        def handler(_request: httpx.Request) -> httpx.Response:
            nonlocal calls
            calls += 1
            return httpx.Response(401, json={"error": "invalid key"})

        client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        adapter = OpenRouterAdapter(settings, client)
        with pytest.raises(ProviderError) as error_info:
            await adapter.complete(
                (ChatMessage(role="user", content="hi"),),
                "lang-detector",
            )
        assert calls == 2
        assert error_info.value.retry_count == 1
        await client.aclose()


class TestProviderSchemaParsing:
    def test_openrouter_body_parses_cached_tokens(self) -> None:
        body = OpenRouterCompletionResponse.model_validate(
            _openrouter_body("ok", prompt_tokens=12, cached=4)
        )
        assert body.usage.prompt_tokens == 12
        assert body.usage.prompt_tokens_details is not None
        assert body.usage.prompt_tokens_details.cached_tokens == 4
        assert body.choices[0].message.content == "ok"


class TestEmbeddingsAdapter:
    async def test_embeddings_parse_values_and_prompt_tokens(self) -> None:
        settings = _settings()

        def handler(request: httpx.Request) -> httpx.Response:
            assert "batchEmbedContents" in str(request.url)
            assert (
                request.headers["x-goog-api-key"]
                == settings.gemini_api_key.get_secret_value()
            )
            return httpx.Response(
                200,
                json={
                    "embeddings": [{"values": [0.1, 0.2, 0.3]}],
                    "usageMetadata": {"promptTokenCount": 7},
                },
            )

        client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        adapter = GeminiEmbeddingsAdapter(settings, client)
        result = await adapter.embed(("hello",))
        assert result.vectors == ((0.1, 0.2, 0.3),)
        assert result.prompt_tokens == 7
        assert result.provider == "gemini"
        assert result.model == "gemini-embedding-001"
        await client.aclose()

    async def test_embeddings_retry_retryable_status_then_succeed(self) -> None:
        settings = _settings()
        responses = [
            httpx.Response(429, json={"error": "rate limited"}),
            httpx.Response(
                200,
                json={"embeddings": [{"values": [0.5]}], "usageMetadata": {}},
            ),
        ]
        calls = 0

        def handler(request: httpx.Request) -> httpx.Response:
            nonlocal calls
            _ = request
            calls += 1
            return responses.pop(0)

        client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        adapter = GeminiEmbeddingsAdapter(settings, client)
        result = await adapter.embed(("hello",))
        assert result.vectors == ((0.5,),)
        assert calls == 2
        await client.aclose()

    async def test_embeddings_timeout_raises_typed_error(self) -> None:
        settings = _settings()

        def handler(request: httpx.Request) -> httpx.Response:
            _ = request
            raise httpx.ReadTimeout("slow")

        client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        adapter = GeminiEmbeddingsAdapter(settings, client)
        with pytest.raises(ProviderTimeoutError):
            await adapter.embed(("hello",))
        await client.aclose()

    async def test_embeddings_malformed_response_raises_provider_error(
        self,
    ) -> None:
        settings = _settings()

        def handler(request: httpx.Request) -> httpx.Response:
            _ = request
            return httpx.Response(200, content=b"not-json")

        client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        adapter = GeminiEmbeddingsAdapter(settings, client)
        with pytest.raises(ProviderError):
            await adapter.embed(("hello",))
        await client.aclose()

    async def test_embeddings_retryable_failure_records_failed_usage(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(embeddings_module, "RETRY_BACKOFF_SECONDS", 0.0)
        settings = _settings()

        def handler(request: httpx.Request) -> httpx.Response:
            _ = request
            return httpx.Response(503, json={"error": "down"})

        client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        adapter = GeminiEmbeddingsAdapter(settings, client)
        with telemetry_session("gemini") as telemetry, pytest.raises(ProviderError):
            await adapter.embed(("hello",))
        assert len(telemetry.usage_records) == 1
        record = telemetry.usage_records[0]
        assert record.outcome == "failed"
        assert record.retry_count == 2
        assert record.provider == "gemini"
        assert record.cost_usd == Decimal("0")
        await client.aclose()

    async def test_embeddings_timeout_records_timeout_usage(self) -> None:
        settings = _settings()

        def handler(request: httpx.Request) -> httpx.Response:
            _ = request
            raise httpx.ReadTimeout("slow")

        client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        adapter = GeminiEmbeddingsAdapter(settings, client)
        with (
            telemetry_session("gemini") as telemetry,
            pytest.raises(ProviderTimeoutError),
        ):
            await adapter.embed(("hello",))
        assert len(telemetry.usage_records) == 1
        record = telemetry.usage_records[0]
        assert record.outcome == "timeout"
        assert record.retry_count == 0
        assert record.cost_usd == Decimal("0")
        await client.aclose()

    async def test_embeddings_reject_unimplemented_provider(self) -> None:
        with pytest.raises(ValueError, match="EMBEDDING_PROVIDER"):
            Settings(_env_file=None, embedding_provider="openai")


class TestRealProviderSmoke:
    async def test_real_openrouter_call_when_key_exists(self) -> None:
        """The ticket's real-provider smoke test, skipped honestly without a key."""
        key = os.environ.get("OPENROUTER_API_KEY", "")
        # Only a genuinely shaped OpenRouter key may leave the test suite:
        # placeholder values (local, CI) skip visibly instead of making a
        # real call that would 401 (ED-29 honesty).
        if not key or "placeholder" in key.lower() or not key.startswith("sk-or-"):
            pytest.skip("no real OPENROUTER_API_KEY in the environment")
        settings = Settings(_env_file=None)
        async with httpx.AsyncClient() as client:
            adapter = OpenRouterAdapter(settings, client)
            result = await adapter.complete(
                (ChatMessage(role="user", content="amar order ta kothay?"),),
                "lang-detector",
                max_output_tokens=50,
                timeout_s=10.0,
            )
        assert result.provider == "openrouter"
        assert result.prompt_tokens > 0
        assert json.loads(result.text)["language"] in {"bn", "banglish", "en"}
