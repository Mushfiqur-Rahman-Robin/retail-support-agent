"""Observability integration tests (OBS-1, FR-23, SPEC Section 15).

Covers the KPI row writer in the decision transaction, duplicate replay
behavior, the full span chain through an in-memory exporter, real LLM usage
rows linked to a decision with fallback outcomes and cost, cache and
fallback degradation flags, and masked request logs.
"""

import asyncio
import json
import logging
from collections.abc import Iterator
from decimal import Decimal

import httpx
import pytest
from fastapi.testclient import TestClient
from opentelemetry.sdk.trace.export.in_memory_span_exporter import (
    InMemorySpanExporter,
)
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, create_async_engine

from src.agents.intent import IntentExtraction
from src.api.main import create_app
from src.config import get_settings
from src.domain.ports import LlmUsageRecord
from src.infrastructure.database import build_database_url
from src.infrastructure.usage_repository import record_pending_usage
from src.llm.client import LlmClient
from src.llm.gemini_adapter import GeminiAdapter
from src.llm.openrouter_adapter import OpenRouterAdapter
from src.observability import (
    KpiWriter,
    MessageTelemetry,
    build_kpi_record,
    configure_logging,
    configure_tracing,
    shutdown_tracing,
)
from tests.integration.conftest import OfflineLlmClient
from tests.integration.test_lookup import SEED_OWNER_PHONE, _next_seq
from tests.integration.test_webhook import RUN_SUFFIX, _event, _run_phone

pytestmark = pytest.mark.integration


@pytest.fixture()
def client(offline_llm: OfflineLlmClient) -> Iterator[TestClient]:
    """The real app with lifespan and the offline LLM client injected."""
    application = create_app()
    with TestClient(application) as test_client:
        application.state.llm_client = offline_llm
        yield test_client


def _post(client: TestClient, payload: dict[str, object]) -> dict[str, object]:
    response = client.post("/webhook", json=payload)
    assert response.status_code == 200, response.text
    body: dict[str, object] = response.json()
    return body


def _query_rows(
    statement: str, parameters: dict[str, object]
) -> list[tuple[object, ...]]:
    async def run() -> list[tuple[object, ...]]:
        engine = create_async_engine(build_database_url(get_settings()))
        try:
            async with engine.connect() as connection:
                rows = await connection.execute(text(statement), parameters)
                return [tuple(row) for row in rows.fetchall()]
        finally:
            await engine.dispose()

    return asyncio.run(run())


def _kpi_rows(event_id: str) -> list[tuple[object, ...]]:
    return _query_rows(
        "SELECT k.tenant_code, k.language, k.intent, k.total_latency_ms, "
        "k.stages::text, k.actions::text, k.provider_calls, k.retries, "
        "k.fallback_used, k.cache_hit, k.outcome, k.cost_usd "
        "FROM kpi_messages k JOIN events e ON e.id = k.event_id "
        "WHERE e.tenant_code = 'aurora' AND e.event_id = :event_id",
        {"event_id": event_id},
    )


class TestKpiMessages:
    def test_kpi_row_is_written_once_per_event_and_fields_match(
        self, client: TestClient
    ) -> None:
        payload = _event(
            "obs-kpi-main",
            1,
            "please check my order status",
            phone=_run_phone("14"),
        )
        first = _post(client, payload)
        second = _post(client, payload)
        assert first["status"] == "processed"
        assert second["status"] == "duplicate"
        rows = _kpi_rows(str(payload["event_id"]))
        assert len(rows) == 1
        (
            tenant_code,
            language,
            intent,
            total_latency_ms,
            stages_text,
            actions_text,
            provider_calls,
            retries,
            fallback_used,
            cache_hit,
            outcome,
            cost_usd,
        ) = rows[0]
        assert tenant_code == "aurora"
        assert language == "en"
        assert intent == "order_status"
        assert int(str(total_latency_ms)) >= 0
        stages = json.loads(str(stages_text))
        assert {"dedup", "order", "guardrail_in", "identity", "language"} <= set(stages)
        assert {"intent", "guardrail_out"} <= set(stages)
        assert json.loads(str(actions_text)) == []
        assert int(str(provider_calls)) == 0
        assert int(str(retries)) == 0
        assert fallback_used is False
        assert cache_hit is False
        assert outcome == "clarified"
        assert Decimal(str(cost_usd)) == Decimal("0")

    def test_late_arrival_writes_late_replay_kpi_row(self, client: TestClient) -> None:
        phone = _run_phone("13")
        _post(client, _event("obs-late-first", 1, "first message", phone=phone))
        late = _post(client, _event("obs-late-second", 1, "late message", phone=phone))
        assert late["status"] == "processed"
        rows = _kpi_rows(str(late["event_id"]))
        assert len(rows) == 1
        assert rows[0][10] == "late_replay"


class TestTracingIntegration:
    def test_lookup_request_produces_the_full_span_chain(
        self, offline_llm: OfflineLlmClient
    ) -> None:
        exporter = InMemorySpanExporter()
        application = create_app()
        with TestClient(application) as test_client:
            application.state.llm_client = offline_llm
            assert configure_tracing(get_settings(), span_exporter=exporter)
            offline_llm.structured_results.append(
                IntentExtraction(intent="order_status", order_refs=["ORD-1000"])
            )
            payload = _event(
                "obs-span-chain",
                _next_seq(SEED_OWNER_PHONE),
                "status of ORD-1000",
                phone=SEED_OWNER_PHONE,
            )
            body = _post(test_client, payload)
            assert "shipped" in str(body["reply"]).lower()
            spans = list(exporter.get_finished_spans())
            shutdown_tracing()
        ordered_names = [
            span.name for span in sorted(spans, key=lambda item: item.start_time or 0)
        ]
        assert ordered_names == [
            "webhook.receive",
            "conversation.order",
            "guardrail.input",
            "identity.resolve",
            "llm.language",
            "llm.intent",
            "handler.lookup",
            "llm.composer",
            "guardrail.output",
            "audit.write",
            "reply.send",
        ]
        rendered = " ".join(f"{dict(span.attributes or {})}" for span in spans)
        assert "+8801716252221" not in rendered
        assert "+880****2221" in rendered


class TestUsageRowsAndMetrics:
    async def test_real_llm_pipeline_links_usage_rows_cost_and_fallback(
        self,
    ) -> None:
        settings = get_settings()
        gemini_answers = [
            _gemini_completion('{"language": "en", "confidence": 0.9}'),
            _gemini_completion(
                '{"intent": "order_status", "order_refs": ["ORD-1000"], '
                '"address": null, "claim": null}'
            ),
            _gemini_completion("Your order ORD-1000 is shipped."),
        ]

        def handler(request: httpx.Request) -> httpx.Response:
            if "openrouter.ai" in str(request.url):
                return httpx.Response(400, json={"error": "provider rejected"})
            return gemini_answers.pop(0)

        provider_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        application = create_app()
        async with application.router.lifespan_context(application):
            application.state.llm_client = LlmClient(
                OpenRouterAdapter(settings, provider_client),
                GeminiAdapter(settings, provider_client),
                settings,
            )
            engine = application.state.engine
            async with engine.connect() as connection:
                rows = await connection.execute(
                    text(
                        "SELECT last_seq FROM conversations WHERE "
                        "tenant_code = 'aurora' AND phone_e164 = :phone"
                    ),
                    {"phone": SEED_OWNER_PHONE},
                )
                row = rows.first()
                next_seq = (int(row[0]) if row is not None else 0) + 1
            event_id = f"obs-real-llm-{RUN_SUFFIX}"
            transport = httpx.ASGITransport(app=application)
            async with httpx.AsyncClient(
                transport=transport, base_url="http://test"
            ) as async_client:
                response = await asyncio.wait_for(
                    async_client.post(
                        "/webhook",
                        json=_event(
                            "obs-real-llm",
                            next_seq,
                            "hello my order আ",
                            phone=SEED_OWNER_PHONE,
                        ),
                    ),
                    timeout=10,
                )
            assert response.status_code == 200, response.text
            assert "shipped" in str(response.json()["reply"]).lower()
            query_engine = create_async_engine(build_database_url(settings))
            try:
                async with query_engine.connect() as connection:
                    decision_rows = await connection.execute(
                        text(
                            "SELECT d.id, d.prompt_versions::text FROM decisions d "
                            "JOIN events e ON e.id = d.event_id "
                            "WHERE e.tenant_code = 'aurora' "
                            "AND e.event_id = :event_id ORDER BY d.id DESC LIMIT 1"
                        ),
                        {"event_id": event_id},
                    )
                    decision_row = decision_rows.first()
                    assert decision_row is not None
                    decision_id = int(decision_row[0])
                    prompt_versions = json.loads(str(decision_row[1]))
                    assert prompt_versions == {
                        "lang-detector": "v1",
                        "intent-extractor": "v2",
                        "reply-composer": "v2",
                    }
                    usage_rows = await connection.execute(
                        text(
                            "SELECT call_type, prompt_version, provider, outcome, "
                            "cost_usd, decision_id FROM llm_usage "
                            "WHERE decision_id = :decision_id ORDER BY id"
                        ),
                        {"decision_id": decision_id},
                    )
                    usage = usage_rows.fetchall()
                    kpi_rows = await connection.execute(
                        text(
                            "SELECT provider_calls, retries, fallback_used, "
                            "cache_hit, cost_usd, outcome, intent, language "
                            "FROM kpi_messages k JOIN events e ON e.id = k.event_id "
                            "WHERE e.tenant_code = 'aurora' "
                            "AND e.event_id = :event_id"
                        ),
                        {"event_id": event_id},
                    )
                    kpi = kpi_rows.one()
            finally:
                await query_engine.dispose()
        await provider_client.aclose()
        assert len(usage) == 6
        call_types = [str(row[0]) for row in usage]
        assert call_types.count("language") == 2
        assert call_types.count("intent") == 2
        assert call_types.count("composer") == 2
        outcomes = [str(row[3]) for row in usage]
        assert outcomes.count("failed") == 3
        assert outcomes.count("succeeded") == 3
        assert all(int(str(row[5])) == decision_id for row in usage)
        expected_versions = {"language": "v1", "intent": "v2", "composer": "v2"}
        assert all(str(row[1]) == expected_versions[str(row[0])] for row in usage)
        total_cost = sum((Decimal(str(row[4])) for row in usage), Decimal("0"))
        assert total_cost == Decimal("0.000030")
        assert int(str(kpi[0])) == 6
        assert int(str(kpi[1])) == 0
        assert kpi[2] is True
        assert kpi[3] is False
        assert Decimal(str(kpi[4])) == Decimal("0.000030")
        assert str(kpi[5]) == "answered"
        assert str(kpi[6]) == "order_status"
        assert str(kpi[7]) == "en"

    async def test_timeout_and_invalid_output_usage_outcomes_persist(
        self, database_connection: AsyncConnection
    ) -> None:
        event_id = f"obs-outcomes-{RUN_SUFFIX}"
        event_rows = await database_connection.execute(
            text(
                "INSERT INTO events (tenant_code, event_id, from_phone_e164, "
                "seq, sent_at, text) VALUES ('aurora', :event_id, "
                "'+8801711000001', 1, now(), 'hello') RETURNING id"
            ),
            {"event_id": event_id},
        )
        event_db_id = int(event_rows.scalar_one())
        decision_rows = await database_connection.execute(
            text(
                "INSERT INTO decisions (event_id, tenant_code, intent, language, "
                "language_confidence, prompt_versions, steps, guardrail_in, "
                "outcome, reply) VALUES (:event_id, 'aurora', 'none', 'en', 0.9, "
                "'{}'::jsonb, '[]'::jsonb, 'pass', 'answered', 'ok') RETURNING id"
            ),
            {"event_id": event_db_id},
        )
        decision_id = int(decision_rows.scalar_one())
        await record_pending_usage(
            database_connection,
            [
                LlmUsageRecord(
                    prompt_id="lang-detector",
                    prompt_version="v1",
                    provider="openrouter",
                    model="google/gemini-2.5-flash-lite",
                    prompt_tokens=0,
                    completion_tokens=0,
                    cached_tokens=0,
                    cost_usd=Decimal("0"),
                    latency_ms=5,
                    ttft_ms=None,
                    retry_count=2,
                    outcome="timeout",
                ),
                LlmUsageRecord(
                    prompt_id="intent-extractor",
                    prompt_version="v1",
                    provider="gemini",
                    model="gemini-3.1-flash-lite",
                    prompt_tokens=10,
                    completion_tokens=5,
                    cached_tokens=0,
                    cost_usd=Decimal("0.000010"),
                    latency_ms=8,
                    ttft_ms=None,
                    retry_count=0,
                    outcome="invalid_output",
                ),
            ],
            decision_id,
        )
        rows = await database_connection.execute(
            text(
                "SELECT call_type, outcome, decision_id, cost_usd FROM llm_usage "
                "WHERE decision_id = :decision_id ORDER BY id"
            ),
            {"decision_id": decision_id},
        )
        stored = rows.fetchall()
        assert [(str(row[0]), str(row[1])) for row in stored] == [
            ("language", "timeout"),
            ("intent", "invalid_output"),
        ]
        assert all(int(str(row[2])) == decision_id for row in stored)
        assert stored[0][3] == Decimal("0")
        assert stored[1][3] == Decimal("0.000010")

    async def test_malformed_primary_response_falls_back_in_pipeline(
        self,
    ) -> None:
        settings = get_settings()
        gemini_answers = [
            _gemini_completion('{"language": "en", "confidence": 0.9}'),
            _gemini_completion(
                '{"intent": "order_status", "order_refs": ["ORD-1000"], '
                '"address": null, "claim": null}'
            ),
            _gemini_completion("Your order ORD-1000 is shipped."),
        ]

        def handler(request: httpx.Request) -> httpx.Response:
            if "openrouter.ai" in str(request.url):
                return httpx.Response(200, content=b"not-json")
            return gemini_answers.pop(0)

        provider_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        application = create_app()
        async with application.router.lifespan_context(application):
            application.state.llm_client = LlmClient(
                OpenRouterAdapter(settings, provider_client),
                GeminiAdapter(settings, provider_client),
                settings,
            )
            engine = application.state.engine
            async with engine.connect() as connection:
                rows = await connection.execute(
                    text(
                        "SELECT last_seq FROM conversations WHERE "
                        "tenant_code = 'aurora' AND phone_e164 = :phone"
                    ),
                    {"phone": SEED_OWNER_PHONE},
                )
                row = rows.first()
                next_seq = (int(row[0]) if row is not None else 0) + 1
            event_id = f"obs-malformed-{RUN_SUFFIX}"
            transport = httpx.ASGITransport(app=application)
            async with httpx.AsyncClient(
                transport=transport, base_url="http://test"
            ) as async_client:
                response = await asyncio.wait_for(
                    async_client.post(
                        "/webhook",
                        json=_event(
                            "obs-malformed",
                            next_seq,
                            "hello my order আ",
                            phone=SEED_OWNER_PHONE,
                        ),
                    ),
                    timeout=10,
                )
            assert response.status_code == 200, response.text
            assert "shipped" in str(response.json()["reply"]).lower()
            query_engine = create_async_engine(build_database_url(settings))
            try:
                async with query_engine.connect() as connection:
                    rows = await connection.execute(
                        text(
                            "SELECT provider_calls, fallback_used, outcome "
                            "FROM kpi_messages k JOIN events e ON e.id = k.event_id "
                            "WHERE e.tenant_code = 'aurora' "
                            "AND e.event_id = :event_id"
                        ),
                        {"event_id": event_id},
                    )
                    stored = rows.one()
            finally:
                await query_engine.dispose()
        await provider_client.aclose()
        assert int(str(stored[0])) == 6
        assert stored[1] is True
        assert str(stored[2]) == "answered"

    async def test_kpi_writer_persists_cache_and_fallback_flags(
        self, database_connection: AsyncConnection
    ) -> None:
        event_id = f"obs-flags-{RUN_SUFFIX}"
        rows = await database_connection.execute(
            text(
                "INSERT INTO events (tenant_code, event_id, from_phone_e164, "
                "seq, sent_at, text) VALUES ('aurora', :event_id, "
                "'+8801711000001', 1, now(), 'hello') RETURNING id"
            ),
            {"event_id": event_id},
        )
        event_db_id = int(rows.scalar_one())
        telemetry = MessageTelemetry(primary_provider="openrouter")
        telemetry.cache_hit = True
        telemetry.record_stage("language", 2)
        telemetry.record_usage(
            LlmUsageRecord(
                prompt_id="lang-detector",
                prompt_version="v1",
                provider="gemini",
                model="gemini-3.1-flash-lite",
                prompt_tokens=10,
                completion_tokens=5,
                cached_tokens=0,
                cost_usd=Decimal("0.000010"),
                latency_ms=5,
                ttft_ms=None,
                retry_count=2,
                outcome="succeeded",
            )
        )
        record = build_kpi_record(
            event_id=event_db_id,
            tenant_code="aurora",
            language="en",
            intent="none",
            outcome="answered",
            telemetry=telemetry,
        )
        await KpiWriter(database_connection).record(record)
        result = await database_connection.execute(
            text(
                "SELECT provider_calls, retries, fallback_used, cache_hit, "
                "cost_usd, stages::text FROM kpi_messages WHERE event_id = :id"
            ),
            {"id": event_db_id},
        )
        stored = result.one()
        assert int(str(stored[0])) == 1
        assert int(str(stored[1])) == 2
        assert stored[2] is True
        assert stored[3] is True
        assert Decimal(str(stored[4])) == Decimal("0.000010")
        assert json.loads(str(stored[5])) == {"language": 2}


class _CollectingLogHandler(logging.Handler):
    """Collect structured log event mappings emitted through the root logger."""

    def __init__(self) -> None:
        super().__init__()
        self.events: list[dict[str, object]] = []

    def emit(self, record: logging.LogRecord) -> None:
        if isinstance(record.msg, dict):
            self.events.append(dict(record.msg))


class TestRequestLogging:
    def test_webhook_log_line_is_masked_and_has_request_context(
        self, client: TestClient
    ) -> None:
        configure_logging(get_settings())
        collector = _CollectingLogHandler()
        root_logger = logging.getLogger()
        root_logger.addHandler(collector)
        try:
            phone = _run_phone("18")
            payload = _event(
                "obs-log-request", 1, "please check my order status", phone=phone
            )
            body = _post(client, payload)
        finally:
            root_logger.removeHandler(collector)
        assert phone not in str(collector.events)
        matching = [
            event
            for event in collector.events
            if event.get("event") == "webhook.processed"
        ]
        assert matching, f"collected={collector.events!r}"
        processed = matching[0]
        assert processed["request_id"]
        assert processed["tenant"] == "aurora"
        assert str(processed["phone_masked"]).endswith(phone[-4:])
        assert processed["decision_id"] == body["decision_id"]
        assert processed["language"] == "en"
        completed = next(
            event
            for event in collector.events
            if event.get("event") == "http.request.completed"
        )
        assert completed["path"] == "/webhook"
        assert completed["status_code"] == 200
        assert completed["request_id"] == processed["request_id"]

    def test_unhandled_500_has_envelope_headers_and_error_logs(self) -> None:
        async def boom() -> None:
            raise RuntimeError("kaboom")

        application = create_app()
        application.add_api_route("/_boom", boom, methods=["GET"])
        collector = _CollectingLogHandler()
        root_logger = logging.getLogger()
        root_logger.addHandler(collector)
        try:
            with TestClient(application, raise_server_exceptions=False) as client:
                response = client.get("/_boom")
        finally:
            root_logger.removeHandler(collector)
        assert response.status_code == 500
        assert response.json() == {
            "error": "internal_error",
            "details": ["unexpected internal error"],
        }
        assert response.headers["x-content-type-options"] == "nosniff"
        assert response.headers["x-frame-options"] == "DENY"
        assert response.headers["referrer-policy"] == "no-referrer"
        request_id = response.headers["x-request-id"]
        assert request_id
        unhandled = next(
            event
            for event in collector.events
            if event.get("event") == "api.unhandled_error"
        )
        assert unhandled["error_type"] == "RuntimeError"
        assert unhandled["request_id"] == request_id
        failed = next(
            event
            for event in collector.events
            if event.get("event") == "http.request.failed"
        )
        assert failed["request_id"] == request_id


def _gemini_completion(text: str) -> httpx.Response:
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
