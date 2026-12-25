"""Integration test for the reply latency budget (FR-18, AC-18.3)."""

import asyncio
import time
import uuid

import pytest
from fastapi.testclient import TestClient

from src.agents.intent import IntentExtraction
from src.api.main import create_app
from src.cache import SemanticCache
from src.config import get_settings
from src.domain.ports import (
    ChatMessage,
    CompletionResult,
    EmbeddingResult,
    OutputModelT,
)
from src.infrastructure.redis_client import build_redis_client
from tests.integration.conftest import OfflineLlmClient
from tests.integration.test_actions import _create_order, _fresh_phone

pytestmark = pytest.mark.integration


class _SlowStructuredLlm(OfflineLlmClient):
    """Offline client whose model calls are slower than the reply budget."""

    async def complete_structured(
        self,
        prompt_id: str,
        prompt_version: str,
        messages: tuple[ChatMessage, ...],
        output_model: type[OutputModelT],
        max_output_tokens: int = 500,
        timeout_s: float = 12.0,
        instruction_suffix: str = "",
    ) -> tuple[OutputModelT, CompletionResult]:
        _ = (
            prompt_id,
            prompt_version,
            messages,
            output_model,
            max_output_tokens,
            timeout_s,
            instruction_suffix,
        )
        await asyncio.sleep(3.0)
        raise AssertionError("slow call must be cancelled by the reply budget")

    async def complete_text(
        self,
        prompt_id: str,
        prompt_version: str,
        messages: tuple[ChatMessage, ...],
        max_output_tokens: int = 500,
        timeout_s: float = 12.0,
        instruction_suffix: str = "",
    ) -> tuple[str, CompletionResult]:
        _ = (
            prompt_id,
            prompt_version,
            messages,
            max_output_tokens,
            timeout_s,
            instruction_suffix,
        )
        await asyncio.sleep(3.0)
        raise AssertionError("slow call must be cancelled by the reply budget")


def test_slow_model_call_past_budget_returns_deterministic_reply(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("REPLY_LATENCY_BUDGET_S", "1")
    get_settings.cache_clear()
    try:
        tenant, phone, order_id = _create_order(
            item="Cotton kurti",
            total=1500,
            status="placed",
            phone=_fresh_phone(),
        )
        slow_llm = _SlowStructuredLlm()
        application = create_app()
        with TestClient(application) as client:
            application.state.llm_client = slow_llm
            started = time.monotonic()
            response = client.post(
                "/webhook",
                json={
                    "event_id": f"redexec-{order_id}",
                    "tenant": tenant,
                    "from": phone,
                    "seq": 1,
                    "sent_at": "2026-12-25T10:00:00+06:00",
                    "text": f"where is my order {order_id} please",
                },
            )
            elapsed = time.monotonic() - started
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["status"] == "processed"
        assert body["reply"]
        assert body["language"] == "en"
        assert elapsed < 2.5
    finally:
        get_settings.cache_clear()


class _SlowEmbeddings:
    """Embedding port slower than the reply latency budget."""

    async def embed(self, texts: tuple[str, ...]) -> EmbeddingResult:
        _ = texts
        await asyncio.sleep(3.0)
        raise AssertionError("slow embedding call must be cancelled by the budget")


def test_slow_embedding_call_respects_reply_budget(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("REPLY_LATENCY_BUDGET_S", "1")
    get_settings.cache_clear()
    try:
        settings = get_settings()
        offline = OfflineLlmClient()
        offline.structured_results.append(
            IntentExtraction(intent="policy_question", order_refs=[])
        )
        redis_client = build_redis_client(settings)
        cache = SemanticCache(
            redis_client,
            settings,
            _SlowEmbeddings(),
        )
        application = create_app()
        with TestClient(application) as client:
            application.state.llm_client = offline
            application.state.semantic_cache = cache
            started = time.monotonic()
            response = client.post(
                "/webhook",
                json={
                    "event_id": f"redexec-{uuid.uuid4().hex[:12]}",
                    "tenant": "aurora",
                    "from": _fresh_phone(),
                    "seq": 1,
                    "sent_at": "2026-12-25T10:00:00+06:00",
                    "text": "What is the delivery time for Dhaka?",
                },
            )
            elapsed = time.monotonic() - started
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["status"] == "processed"
        assert body["reply"]
        assert elapsed < 2.5
    finally:
        get_settings.cache_clear()
