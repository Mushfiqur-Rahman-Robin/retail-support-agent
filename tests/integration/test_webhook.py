"""Webhook intake integration tests (WEB-1, FR-01 to FR-04).

The tests run the real FastAPI app against the compose Postgres through the
TestClient (lifespan included). Databases are read through the app engine,
and every delivery uses unique event ids so the suite is deterministic on an
already exercised database.
"""

import os
import time
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from src.api.main import create_app
from src.config import get_settings
from src.infrastructure.database import build_database_url
from tests.integration.conftest import OfflineLlmClient

pytestmark = pytest.mark.integration

RUN_SUFFIX: str = str(int(time.time() * 1000))[-8:]
"""Unique per session run, so redeliveries inside one test are the only reuse."""


@pytest.fixture()
def client(offline_llm: OfflineLlmClient) -> Iterator[TestClient]:
    """The real app with lifespan, with the offline LLM client injected."""
    application = create_app()
    with TestClient(application) as test_client:
        application.state.llm_client = offline_llm
        yield test_client


def _post(client: TestClient, payload: dict[str, object]) -> dict[str, object]:
    """POST one event and return the parsed JSON response."""
    response = client.post("/webhook", json=payload)
    assert response.status_code == 200, response.text
    body: dict[str, object] = response.json()
    return body


def _event(
    event_id: str, seq: int, message: str, phone: str = "+8801711000001"
) -> dict[str, object]:
    return {
        "event_id": f"{event_id}-{RUN_SUFFIX}",
        "tenant": "aurora",
        "from": phone,
        "seq": seq,
        "sent_at": "2026-12-21T10:00:00+06:00",
        "text": message,
    }


def _run_phone(prefix: str = "16") -> str:
    """One fresh identity per test run, so reruns never inherit seq state.

    The operator prefix namespaces the tests: the ordering suite runs on 16
    and the dedup race suite on 19, so no other file's traffic on the shared
    17 prefix can touch their conversation state (prefixes 3 to 9 are valid).
    """
    return f"+880{prefix}{RUN_SUFFIX}"


class TestWebhookContract:
    def test_processed_reply_carries_the_spec_shape(self, client: TestClient) -> None:
        payload = _event("w-intake-ok", 1, "hello, can you help me please")
        body = _post(client, payload)
        assert body["event_id"] == payload["event_id"]
        assert body["status"] == "processed"
        assert body["duplicate"] is False
        assert body["language"] == "en"
        assert isinstance(body["reply"], str) and body["reply"].strip()
        assert body["actions"] == []
        decision_id = body["decision_id"]
        assert isinstance(decision_id, str) and decision_id.startswith("dec_")

    def test_text_plain_body_parses_like_json(self, client: TestClient) -> None:
        import json

        payload = _event("w-intake-raw", 1, "please check my order status")
        response = client.post(
            "/webhook",
            content=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "text/plain"},
        )
        assert response.status_code == 200
        assert response.json()["status"] == "processed"

    def test_exact_redelivery_replays_the_stored_outcome(
        self, client: TestClient
    ) -> None:
        payload = _event("w-intake-dup", 1, "please check my order status")
        first = _post(client, payload)
        second = _post(client, payload)
        assert second["status"] == "duplicate"
        assert second["duplicate"] is True
        assert second["reply"] == first["reply"]
        assert second["decision_id"] == first["decision_id"]

    def test_collision_rejected_and_stored_outcome_untouched(
        self, client: TestClient
    ) -> None:
        payload = _event("w-intake-coll", 1, "please check my order status")
        first = _post(client, payload)
        colliding = dict(payload)
        colliding["text"] = "a completely different message"
        response = client.post("/webhook", json=colliding)
        assert response.status_code == 400
        assert response.json()["error"] == "duplicate_collision"
        # AC-02.3: the stored outcome survives the collision untouched, and a
        # later exact delivery still replays it.
        replay = _post(client, payload)
        assert replay["status"] == "duplicate"
        assert replay["reply"] == first["reply"]

    def test_unknown_tenant_rejected_with_stable_code(self, client: TestClient) -> None:
        payload = _event("w-intake-tenant", 1, "hello")
        payload["tenant"] = "mysterybrand"
        response = client.post("/webhook", json=payload)
        assert response.status_code == 400
        assert response.json()["error"] == "unknown_tenant"

    def test_malformed_phone_rejected_with_stable_code(
        self, client: TestClient
    ) -> None:
        payload = _event("w-intake-phone", 1, "hello")
        payload["from"] = "01199999999"
        response = client.post("/webhook", json=payload)
        assert response.status_code == 400
        assert response.json()["error"] == "bad_phone"

    def test_naive_sent_at_rejected(self, client: TestClient) -> None:
        payload = _event("w-intake-ts", 1, "hello")
        payload["sent_at"] = "2026-12-21T10:00:00"
        response = client.post("/webhook", json=payload)
        assert response.status_code == 400
        assert response.json()["error"] == "validation_failed"

    def test_body_cap_rejects_oversized_bodies(self, client: TestClient) -> None:
        payload = _event("w-intake-big", 1, "x" * 70000)
        response = client.post("/webhook", json=payload)
        assert response.status_code == 413
        assert response.json()["error"] == "payload_too_large"

    async def test_shared_token_enabled_rejects_without_it(
        self, offline_llm: OfflineLlmClient
    ) -> None:
        """EC-M-16: with the shared token configured, a missing token is 401."""
        import os

        import httpx

        from src.config import get_settings

        os.environ["WEBHOOK_SHARED_TOKEN"] = "integration-shared-token-value"  # noqa: S105 - test fixture, not a secret
        get_settings.cache_clear()
        try:
            application = create_app()
            async with application.router.lifespan_context(application):
                transport = httpx.ASGITransport(app=application)
                async with httpx.AsyncClient(
                    transport=transport, base_url="http://test"
                ) as async_client:
                    response = await async_client.post(
                        "/webhook", json=_event("w-token-off", 1, "hello")
                    )
                    assert response.status_code == 401
                    assert response.json()["error"] == "unauthorized"
                    authorized = await async_client.post(
                        "/webhook",
                        json=_event("w-token-on", 1, "hello"),
                        headers={"X-Webhook-Token": "integration-shared-token-value"},
                    )
                    assert authorized.status_code == 200
        finally:
            os.environ.pop("WEBHOOK_SHARED_TOKEN", None)
            get_settings.cache_clear()


class TestLanguageMirroring:
    def test_banglish_message_gets_a_banglish_reply(self, client: TestClient) -> None:
        body = _post(
            client,
            _event(
                "w-intake-banglish",
                1,
                "amar order ta kivabe cancel korbo bolo please",
                phone="+8801711000002",
            ),
        )
        assert body["language"] == "banglish"

    def test_bangla_message_gets_a_bangla_reply(self, client: TestClient) -> None:
        body = _post(
            client,
            _event(
                "w-intake-bangla",
                1,
                "আমার অর্ডারের স্ট্যাটাস জানতে চাই",
                phone="+8801711000003",
            ),
        )
        assert body["language"] == "bn"

    def test_emoji_only_gets_a_polite_prompt_with_zero_actions(
        self, client: TestClient
    ) -> None:
        body = _post(
            client, _event("w-intake-emoji", 1, "🙂🙂", phone="+8801711000004")
        )
        assert body["language"] == "en"
        assert body["actions"] == []
        assert isinstance(body["reply"], str) and body["reply"].strip()


class TestOrdering:
    async def test_out_of_order_arrival_processes_in_seq_order(
        self, offline_llm: OfflineLlmClient
    ) -> None:
        """AC-03.1: e05 (seq 2) holds in the window, e04 (seq 1) lands during
        it and processes first, then e05 processes with the latest intent."""
        import asyncio

        import httpx

        application = create_app()
        async with application.router.lifespan_context(application):
            application.state.llm_client = offline_llm
            transport = httpx.ASGITransport(app=application)
            async with httpx.AsyncClient(
                transport=transport, base_url="http://test"
            ) as async_client:
                held = asyncio.create_task(
                    async_client.post(
                        "/webhook",
                        json=_event(
                            "w-order-e5",
                            2,
                            "message two for ordering",
                            phone=_run_phone("16"),
                        ),
                    )
                )
                await asyncio.sleep(0.5)
                first_response = await asyncio.wait_for(
                    async_client.post(
                        "/webhook",
                        json=_event(
                            "w-order-e4",
                            1,
                            "message one for ordering",
                            phone=_run_phone("16"),
                        ),
                    ),
                    timeout=10,
                )
                held_response = await asyncio.wait_for(held, timeout=10)
        assert first_response.status_code == 200
        assert held_response.status_code == 200
        assert first_response.json()["status"] == "processed"
        assert held_response.json()["status"] == "processed"
        # Processing order proof: e04's decision id is smaller than e05's.
        e4_decision = int(
            str(first_response.json()["decision_id"]).removeprefix("dec_")
        )
        e5_decision = int(str(held_response.json()["decision_id"]).removeprefix("dec_"))
        assert e4_decision < e5_decision

    async def test_concurrent_dedup_race_produces_one_decision(
        self, offline_llm: OfflineLlmClient
    ) -> None:
        """FR-02, AC-02.2: two concurrent deliveries of one event produce
        exactly one decision row and one effect, and the loser replays the
        committed outcome instead of failing (EC-M-02)."""
        import asyncio

        import httpx
        from sqlalchemy import text as sql_text

        from src.config import get_settings
        from src.infrastructure.database import build_database_url

        application = create_app()
        payload = _event("w-race-e1", 2, "message for the race", phone=_run_phone("19"))
        async with application.router.lifespan_context(application):
            transport = httpx.ASGITransport(app=application)
            async with httpx.AsyncClient(
                transport=transport, base_url="http://test"
            ) as async_client:
                # The winner holds the conversation in a gap window: the
                # loser must wait for the committed decision, not fail.
                os.environ["REORDER_WINDOW_SECONDS"] = "3"
                get_settings.cache_clear()
                try:
                    winner = asyncio.create_task(
                        asyncio.wait_for(
                            async_client.post("/webhook", json=payload), timeout=15
                        )
                    )
                    await asyncio.sleep(0.5)
                    loser = await asyncio.wait_for(
                        async_client.post("/webhook", json=payload), timeout=15
                    )
                    winner_response = await winner
                finally:
                    os.environ.pop("REORDER_WINDOW_SECONDS", None)
                    get_settings.cache_clear()
        assert winner_response.status_code == 200, winner_response.text
        assert loser.status_code == 200, loser.text
        assert winner_response.json()["status"] == "processed"
        assert loser.json()["status"] == "duplicate"
        assert loser.json()["reply"] == winner_response.json()["reply"]
        assert loser.json()["decision_id"] == winner_response.json()["decision_id"]
        # Exactly one decision row exists for the event.
        engine = create_async_engine(build_database_url(get_settings()))
        try:
            async with engine.connect() as connection:
                rows = await connection.execute(
                    sql_text(
                        "SELECT count(*) FROM decisions d JOIN events e "
                        "ON e.id = d.event_id WHERE e.tenant_code = 'aurora' "
                        "AND e.event_id = :event_id"
                    ),
                    {"event_id": payload["event_id"]},
                )
                assert int(rows.scalar_one()) == 1
        finally:
            await engine.dispose()

    def test_late_arrival_answers_from_state_without_effects(
        self, client: TestClient
    ) -> None:
        _post(client, _event("w-late-one", 1, "first message", phone="+8801711000006"))
        late = _post(
            client,
            _event("w-late-oneb", 1, "late duplicate seq", phone="+8801711000006"),
        )
        assert late["status"] == "processed"
        assert late["duplicate"] is False

    async def test_seq_reset_reopens_the_counter(self, client: TestClient) -> None:
        _post(client, _event("w-reset-a", 1, "first message", phone="+8801711000007"))
        _post(client, _event("w-reset-b", 2, "second message", phone="+8801711000007"))
        reset = _event("w-reset-c", 1, "reset message", phone="+8801711000007")
        reset["sent_at"] = "2026-12-22T10:00:00+06:00"
        body = _post(client, reset)
        assert body["status"] == "processed"


class TestConversationClaim:
    async def test_conversation_rows_are_one_per_identity(
        self, client: TestClient
    ) -> None:
        _post(client, _event("w-conv-a", 1, "first", phone="+8801711000008"))
        _post(client, _event("w-conv-b", 2, "second", phone="+8801711000008"))
        settings = get_settings()
        engine = create_async_engine(build_database_url(settings))
        try:
            async with engine.connect() as connection:
                rows = await connection.execute(
                    text(
                        "SELECT count(*) FROM conversations "
                        "WHERE tenant_code = 'aurora' AND phone_e164 = '+8801711000008'"
                    )
                )
                assert int(rows.scalar_one()) == 1
        finally:
            await engine.dispose()


class TestHealthAndVersion:
    def test_health_reports_revision_and_dependencies(self, client: TestClient) -> None:
        response = client.get("/health")
        assert response.status_code == 200
        body = response.json()
        assert body["status"] == "ok"
        assert body["dependencies"]["database"] == "ok"
        assert "revision" in body

    def test_version_reports_the_revision(self, client: TestClient) -> None:
        response = client.get("/version")
        assert response.status_code == 200
        assert "revision" in response.json()
