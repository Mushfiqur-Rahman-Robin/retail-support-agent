"""Integration tests for analytics, ingestion reports and provenance (ANL-1)."""

import json
import uuid
from collections.abc import Iterator
from typing import Any, cast

import pytest
from argon2 import PasswordHasher
from fastapi.testclient import TestClient

from src.agents.intent import IntentExtraction
from src.api.main import create_app
from src.config import get_settings
from src.domain.phone import normalize_bangladeshi_phone
from tests.integration.conftest import OfflineLlmClient
from tests.integration.test_actions import (
    _create_order,
    _event,
    _fresh_phone,
    _post,
    _query,
    _upload_image,
)
from tests.integration.test_money import FakeGateway, _latest_request, _run_worker

pytestmark = pytest.mark.integration

HASHER = PasswordHasher(time_cost=1, memory_cost=8192, parallelism=1)
PASSWORD = "correct horse battery staple"  # noqa: S105 - test only placeholder  # pragma: allowlist secret
ANALYTICS_TENANT = "anltest"


@pytest.fixture()
def analytics_client(monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    password_hash = HASHER.hash(PASSWORD)
    staff_json = json.dumps(
        [
            {
                "username": "analyst",
                "role": "admin",
                "active": True,
                "password_hash": password_hash,
                "tenant_code": ANALYTICS_TENANT,
            },
            {
                "username": "auditor",
                "role": "viewer",
                "active": True,
                "password_hash": password_hash,
                "tenant_code": "aurora",
            },
            {
                "username": "group_viewer",
                "role": "viewer",
                "active": True,
                "password_hash": password_hash,
            },
        ]
    )
    monkeypatch.setenv("STAFF_USERS_JSON", staff_json)
    monkeypatch.setenv("FAILURE_SEAM_ENABLED", "true")
    _query(
        "INSERT INTO tenants (code, name) VALUES (:code, 'Analytics Test') "
        "ON CONFLICT (code) DO NOTHING",
        {"code": ANALYTICS_TENANT},
    )
    get_settings.cache_clear()
    application = create_app()
    offline = OfflineLlmClient()
    try:
        with TestClient(application) as client:
            application.state.llm_client = offline
            yield client
    finally:
        _cleanup_analytics_tenant()
        get_settings.cache_clear()


def _cleanup_analytics_tenant() -> None:
    _query(
        "DELETE FROM kpi_messages WHERE tenant_code = :tenant",
        {"tenant": ANALYTICS_TENANT},
    )
    _query(
        "DELETE FROM outbox WHERE payload->>'action_request_id' IN ("
        "SELECT id::text FROM action_requests WHERE tenant_code = :tenant)",
        {"tenant": ANALYTICS_TENANT},
    )
    _query(
        "DELETE FROM provider_calls WHERE action_request_id IN ("
        "SELECT id FROM action_requests WHERE tenant_code = :tenant)",
        {"tenant": ANALYTICS_TENANT},
    )
    _query(
        "DELETE FROM approvals WHERE action_request_id IN ("
        "SELECT id FROM action_requests WHERE tenant_code = :tenant)",
        {"tenant": ANALYTICS_TENANT},
    )
    _query(
        "DELETE FROM llm_usage WHERE decision_id IN ("
        "SELECT id FROM decisions WHERE tenant_code = :tenant) OR "
        "action_request_id IN (SELECT id FROM action_requests "
        "WHERE tenant_code = :tenant)",
        {"tenant": ANALYTICS_TENANT},
    )
    import asyncio

    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import create_async_engine

    from src.infrastructure.database import build_database_url

    async def wipe() -> None:
        engine = create_async_engine(build_database_url(get_settings()))
        try:
            async with engine.begin() as connection:
                await connection.execute(
                    text("SET LOCAL session_replication_role = 'replica'")
                )
                await connection.execute(
                    text(
                        "DELETE FROM audit_events WHERE tenant_code = :tenant "
                        "OR action_request_id IN (SELECT id FROM action_requests "
                        "WHERE tenant_code = :tenant) "
                        "OR decision_id IN (SELECT id FROM decisions "
                        "WHERE tenant_code = :tenant)"
                    ),
                    {"tenant": ANALYTICS_TENANT},
                )
                await connection.execute(
                    text("DELETE FROM action_requests WHERE tenant_code = :tenant"),
                    {"tenant": ANALYTICS_TENANT},
                )
                await connection.execute(
                    text("DELETE FROM handovers WHERE tenant_code = :tenant"),
                    {"tenant": ANALYTICS_TENANT},
                )
                await connection.execute(
                    text("DELETE FROM decisions WHERE tenant_code = :tenant"),
                    {"tenant": ANALYTICS_TENANT},
                )
                await connection.execute(
                    text("DELETE FROM events WHERE tenant_code = :tenant"),
                    {"tenant": ANALYTICS_TENANT},
                )
                await connection.execute(
                    text("DELETE FROM orders WHERE tenant_code = :tenant"),
                    {"tenant": ANALYTICS_TENANT},
                )
                await connection.execute(
                    text("DELETE FROM tenants WHERE code = :tenant"),
                    {"tenant": ANALYTICS_TENANT},
                )
        finally:
            await engine.dispose()

    asyncio.run(wipe())


def _login(client: TestClient, username: str) -> str:
    response = client.post(
        "/api/v1/staff/session",
        json={"username": username, "password": PASSWORD},
    )
    assert response.status_code == 200, response.text
    return str(response.json()["token"])


def _insert_event(event_id: str, tenant: str, phone: str) -> int:
    rows = _query(
        "INSERT INTO events (tenant_code, event_id, from_phone_e164, seq, sent_at, "
        "text, status) VALUES (:tenant, :event_id, :phone, 1, now(), 'test', "
        "'processed') RETURNING id",
        {"tenant": tenant, "event_id": event_id, "phone": phone},
    )
    return int(str(rows[0][0]))


def _insert_kpi(
    event_db_id: int,
    tenant: str,
    latency_ms: int,
    cost_usd: float,
    *,
    cache_hit: bool = False,
    fallback_used: bool = False,
    outcome: str = "answered",
) -> None:
    _query(
        "INSERT INTO kpi_messages (event_id, tenant_code, language, intent, "
        "total_latency_ms, stages, actions, provider_calls, retries, "
        "fallback_used, cache_hit, outcome, cost_usd) VALUES "
        "(:event_id, :tenant, 'en', 'order_status', :latency, '{}'::jsonb, "
        "'[]'::jsonb, 0, 0, :fallback, :cache, :outcome, :cost)",
        {
            "event_id": event_db_id,
            "tenant": tenant,
            "latency": latency_ms,
            "fallback": fallback_used,
            "cache": cache_hit,
            "outcome": outcome,
            "cost": cost_usd,
        },
    )


def _seed_analytics_fixture() -> str:
    """Insert five aurora-equivalent anltest messages and linked records."""
    phone = normalize_bangladeshi_phone(_fresh_phone())
    event_db_ids = []
    for index in range(5):
        event_id = f"anl-sum-{uuid.uuid4().hex[:8]}-{index}"
        event_db_ids.append(_insert_event(event_id, ANALYTICS_TENANT, phone))
    latencies = [100, 200, 300, 400, 500]
    outcomes = ["blocked", "refused", "error", "answered", "answered"]
    for index, event_db_id in enumerate(event_db_ids):
        _insert_kpi(
            event_db_id,
            ANALYTICS_TENANT,
            latencies[index],
            0.001 * (index + 1),
            cache_hit=index < 2,
            fallback_used=index == 0,
            outcome=outcomes[index],
        )
    decision_rows = _query(
        "INSERT INTO decisions (event_id, tenant_code, intent, language, "
        "language_confidence, prompt_versions, steps, guardrail_in, "
        "guardrail_out, outcome, reply) VALUES "
        "(:event_id, :tenant, 'order_status', 'en', 0.9, '{}'::jsonb, "
        "'[]'::jsonb, 'pass', 'pass', 'answered', 'ok') RETURNING id",
        {"event_id": event_db_ids[0], "tenant": ANALYTICS_TENANT},
    )
    decision_id = int(str(decision_rows[0][0]))
    for model, outcome, cost in (
        ("model-a", "succeeded", 0.002),
        ("model-a", "timeout", 0.0005),
        ("model-b", "failed", 0.001),
    ):
        _query(
            "INSERT INTO llm_usage (decision_id, call_type, provider, model, "
            "prompt_version, prompt_tokens, completion_tokens, cached_tokens, "
            "cost_usd, latency_ms, outcome) VALUES "
            "(:decision_id, 'intent', 'openrouter', :model, 'v1', 10, 5, 0, "
            ":cost, 10, :outcome)",
            {
                "decision_id": decision_id,
                "model": model,
                "cost": cost,
                "outcome": outcome,
            },
        )
    order_tenant, order_phone, order_id = _create_order(
        tenant=ANALYTICS_TENANT,
        item="Test item",
        total=1500,
        status="delivered",
        payment="card",
        phone=phone,
    )
    assert order_tenant == ANALYTICS_TENANT and order_phone == phone
    policy_id = 1
    _query(
        "INSERT INTO action_requests (id, tenant_code, order_tenant_code, "
        "order_id, customer_phone_e164, type, amount_bdt, reason, status, "
        "idempotency_key, threshold_bdt, requesting_event_id, policy_version_id) "
        "VALUES (CAST(:id AS uuid), :tenant, :tenant, :order_id, :phone, "
        "'refund', 1500, 'damaged', 'pending_approval', :key, 2000, :event, "
        ":policy)",
        {
            "id": str(uuid.uuid4()),
            "tenant": ANALYTICS_TENANT,
            "order_id": order_id,
            "phone": phone,
            "key": f"k-{uuid.uuid4().hex}",
            "event": event_db_ids[1],
            "policy": policy_id,
        },
    )
    succeeded_id = str(uuid.uuid4())
    _query(
        "INSERT INTO action_requests (id, tenant_code, order_tenant_code, "
        "order_id, customer_phone_e164, type, amount_bdt, reason, status, "
        "idempotency_key, threshold_bdt, requesting_event_id, policy_version_id) "
        "VALUES (CAST(:id AS uuid), :tenant, :tenant, :order_id, :phone, "
        "'refund', 1500, 'damaged', 'succeeded', :key, 2000, :event, :policy)",
        {
            "id": succeeded_id,
            "tenant": ANALYTICS_TENANT,
            "order_id": order_id,
            "phone": phone,
            "key": f"k-{uuid.uuid4().hex}",
            "event": event_db_ids[2],
            "policy": policy_id,
        },
    )
    _query(
        "INSERT INTO audit_events (actor_type, actor_id, tenant_code, "
        "action_request_id, action, payload) VALUES "
        "('system', 'worker', :tenant, CAST(:id AS uuid), "
        "'refund_held_for_staff', '{}'::jsonb)",
        {"tenant": ANALYTICS_TENANT, "id": succeeded_id},
    )
    return phone


class TestAnalyticsSummary:
    def test_summary_aggregates_match_seeded_rows_and_percentiles(
        self, analytics_client: TestClient
    ) -> None:
        _seed_analytics_fixture()
        token = _login(analytics_client, "analyst")
        response = analytics_client.get(
            "/api/v1/analytics/summary?window=24h",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["window"] == "24h"
        assert set(body["brands"]) == {ANALYTICS_TENANT}
        metrics = body["brands"][ANALYTICS_TENANT]
        assert body["total"]["messages"] == metrics["messages"] == 5
        assert metrics["p50_ms"] == pytest.approx(300.0)
        assert metrics["p95_ms"] == pytest.approx(480.0)
        assert metrics["p99_ms"] == pytest.approx(496.0)
        assert metrics["cost_usd"] == pytest.approx(0.015)
        assert metrics["average_cost_per_message_usd"] == pytest.approx(0.003)
        assert metrics["monthly_projection_usd"] == pytest.approx(0.45)
        assert metrics["spend_by_model"]["model-a"] == pytest.approx(0.0025)
        assert metrics["spend_by_model"]["model-b"] == pytest.approx(0.001)
        assert metrics["failures_by_kind"]["blocked"] == 1
        assert metrics["failures_by_kind"]["refused"] == 1
        assert metrics["failures_by_kind"]["error"] == 1
        assert metrics["failures_by_kind"]["llm_failed"] == 1
        assert metrics["failures_by_kind"]["llm_timeout"] == 1
        assert metrics["failures_by_kind"]["refund_held"] == 1
        assert metrics["pending_approvals"]["count"] == 1
        assert metrics["pending_approvals"]["oldest_age_seconds"] >= 0
        assert metrics["refund_outcomes"]["pending_approval"] == 1
        assert metrics["refund_outcomes"]["succeeded"] == 1
        assert metrics["cache_hit_rate"] == pytest.approx(0.4)
        assert metrics["fallback_usage_rate"] == pytest.approx(0.2)
        assert metrics["fallback_count"] == 1
        assert metrics["error_rate"] == pytest.approx(0.2)
        assert [alert["code"] for alert in metrics["alerts"]] == ["error_rate"]
        assert body["total"]["alerts"] == []

    def test_alert_thresholds_are_configurable_and_page_shows_warning(
        self,
        analytics_client: TestClient,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        _seed_analytics_fixture()
        monkeypatch.setenv("ALERT_ERROR_RATE_THRESHOLD", "1.0")
        monkeypatch.setenv("ALERT_COST_PER_MESSAGE_USD", "0.001")
        monkeypatch.setenv("ALERT_PENDING_APPROVAL_AGE_SECONDS", "1")
        get_settings.cache_clear()
        _query(
            "UPDATE action_requests SET created_at = now() - interval '2 hours' "
            "WHERE tenant_code = :tenant",
            {"tenant": ANALYTICS_TENANT},
        )
        token = _login(analytics_client, "analyst")
        headers = {"Authorization": f"Bearer {token}"}
        response = analytics_client.get(
            "/api/v1/analytics/summary?window=24h", headers=headers
        )
        assert response.status_code == 200, response.text
        codes = {
            alert["code"]
            for alert in response.json()["brands"][ANALYTICS_TENANT]["alerts"]
        }
        assert codes == {"cost_per_message", "pending_approval_age"}
        assert response.json()["total"]["alerts"] == []
        page = analytics_client.get("/analytics", headers=headers)
        assert page.status_code == 200
        assert "Warning" in page.text
        assert 'data-alert-code="cost_per_message"' in page.text
        assert 'data-alert-code="pending_approval_age"' in page.text
        assert "All monitored thresholds are within target" not in page.text

    def test_error_rate_counts_failed_refund_and_held_refund_in_isolation(
        self, analytics_client: TestClient
    ) -> None:
        phone = normalize_bangladeshi_phone(_fresh_phone())
        event_ids = [
            _insert_event(
                f"anl-rate-{uuid.uuid4().hex[:8]}-{i}", ANALYTICS_TENANT, phone
            )
            for i in range(4)
        ]
        for event_db_id in event_ids:
            _insert_kpi(event_db_id, ANALYTICS_TENANT, 100, 0.001, outcome="answered")
        order_tenant, order_phone, order_id = _create_order(
            tenant=ANALYTICS_TENANT,
            item="Rate test item",
            total=1500,
            status="delivered",
            payment="card",
            phone=phone,
        )
        assert order_tenant == ANALYTICS_TENANT and order_phone == phone
        failed_action_id = str(uuid.uuid4())
        _query(
            "INSERT INTO action_requests (id, tenant_code, order_tenant_code, "
            "order_id, customer_phone_e164, type, amount_bdt, reason, status, "
            "idempotency_key, threshold_bdt, requesting_event_id, policy_version_id) "
            "VALUES (CAST(:id AS uuid), :tenant, :tenant, :order_id, :phone, "
            "'refund', 1500, 'damaged', 'failed', :key, 2000, :event, 1)",
            {
                "id": failed_action_id,
                "tenant": ANALYTICS_TENANT,
                "order_id": order_id,
                "phone": phone,
                "key": f"k-{uuid.uuid4().hex}",
                "event": event_ids[0],
            },
        )
        held_action_id = str(uuid.uuid4())
        _query(
            "INSERT INTO action_requests (id, tenant_code, order_tenant_code, "
            "order_id, customer_phone_e164, type, amount_bdt, reason, status, "
            "idempotency_key, threshold_bdt, requesting_event_id, policy_version_id) "
            "VALUES (CAST(:id AS uuid), :tenant, :tenant, :order_id, :phone, "
            "'refund', 1500, 'damaged', 'succeeded', :key, 2000, :event, 1)",
            {
                "id": held_action_id,
                "tenant": ANALYTICS_TENANT,
                "order_id": order_id,
                "phone": phone,
                "key": f"k-{uuid.uuid4().hex}",
                "event": event_ids[1],
            },
        )
        _query(
            "INSERT INTO audit_events (actor_type, actor_id, tenant_code, "
            "action_request_id, action, payload) VALUES "
            "('system', 'worker', :tenant, CAST(:id AS uuid), "
            "'refund_held_for_staff', '{}'::jsonb)",
            {"tenant": ANALYTICS_TENANT, "id": held_action_id},
        )
        decision_rows = _query(
            "INSERT INTO decisions (event_id, tenant_code, intent, language, "
            "language_confidence, prompt_versions, steps, guardrail_in, "
            "guardrail_out, outcome, reply) VALUES "
            "(:event_id, :tenant, 'order_status', 'en', 0.9, '{}'::jsonb, "
            "'[]'::jsonb, 'pass', 'pass', 'answered', 'ok') RETURNING id",
            {"event_id": event_ids[2], "tenant": ANALYTICS_TENANT},
        )
        decision_id = int(str(decision_rows[0][0]))
        for _ in range(5):
            _query(
                "INSERT INTO llm_usage (decision_id, call_type, provider, model, "
                "prompt_version, prompt_tokens, completion_tokens, cached_tokens, "
                "cost_usd, latency_ms, outcome) VALUES "
                "(:decision_id, 'intent', 'openrouter', 'model-a', 'v1', 1, 1, 0, "
                "0, 1, 'failed')",
                {"decision_id": decision_id},
            )
        token = _login(analytics_client, "analyst")
        response = analytics_client.get(
            "/api/v1/analytics/summary?window=24h",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert response.status_code == 200, response.text
        metric = response.json()["brands"][ANALYTICS_TENANT]
        assert metric["messages"] == 4
        assert metric["error_rate"] == pytest.approx(0.5)
        assert metric["failures_by_kind"]["refund_failed"] == 1
        assert metric["failures_by_kind"]["refund_held"] == 1
        assert metric["failures_by_kind"]["llm_failed"] == 5

    def test_error_rate_counts_user_visible_errors_not_degraded_model_calls(
        self, analytics_client: TestClient
    ) -> None:
        _seed_analytics_fixture()
        decision_id = int(
            str(
                _query(
                    "SELECT id FROM decisions WHERE tenant_code = :tenant "
                    "ORDER BY id DESC LIMIT 1",
                    {"tenant": ANALYTICS_TENANT},
                )[0][0]
            )
        )
        for _ in range(10):
            _query(
                "INSERT INTO llm_usage (decision_id, call_type, provider, model, "
                "prompt_version, prompt_tokens, completion_tokens, cached_tokens, "
                "cost_usd, latency_ms, outcome) VALUES "
                "(:decision_id, 'intent', 'openrouter', 'model-a', 'v1', 1, 1, 0, "
                "0, 1, 'failed')",
                {"decision_id": decision_id},
            )
        token = _login(analytics_client, "analyst")
        response = analytics_client.get(
            "/api/v1/analytics/summary?window=24h",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert response.status_code == 200, response.text
        metric = response.json()["brands"][ANALYTICS_TENANT]
        assert metric["error_rate"] == pytest.approx(0.2)
        assert metric["error_rate"] <= 1.0
        assert metric["failures_by_kind"]["llm_failed"] == 11
        assert metric["failures_by_kind"]["llm_timeout"] == 1

    def test_summary_requires_auth_and_validates_window(
        self, analytics_client: TestClient
    ) -> None:
        unauth = analytics_client.get("/api/v1/analytics/summary")
        assert unauth.status_code == 401
        token = _login(analytics_client, "analyst")
        for bad_window in ("bad", "999999999999999999999d"):
            invalid = analytics_client.get(
                f"/api/v1/analytics/summary?window={bad_window}",
                headers={"Authorization": f"Bearer {token}"},
            )
            assert invalid.status_code == 400
            assert invalid.json()["error"] == "validation_failed"

    def test_summary_is_tenant_scoped_for_brand_viewer(
        self, analytics_client: TestClient
    ) -> None:
        token = _login(analytics_client, "auditor")
        response = analytics_client.get(
            "/api/v1/analytics/summary?window=24h",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert response.status_code == 200
        brands = response.json()["brands"]
        assert ANALYTICS_TENANT not in brands
        assert "aurora" in brands


class TestCustomerDrilldown:
    def test_admin_customer_drilldown_and_role_gate(
        self, analytics_client: TestClient
    ) -> None:
        phone = _seed_analytics_fixture()
        admin_token = _login(analytics_client, "analyst")
        local_format = phone.replace("+880", "0")
        response = analytics_client.get(
            f"/api/v1/analytics/customer/{local_format}?window=24h",
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["phone_e164"] == phone
        assert body["brands"][ANALYTICS_TENANT]["messages"] == 5
        assert body["total"]["messages"] == 5
        assert len(body["refunds"]) == 2
        viewer_token = _login(analytics_client, "auditor")
        forbidden = analytics_client.get(
            f"/api/v1/analytics/customer/{local_format}",
            headers={"Authorization": f"Bearer {viewer_token}"},
        )
        assert forbidden.status_code == 403
        bad_phone = analytics_client.get(
            "/api/v1/analytics/customer/011123",
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        assert bad_phone.status_code == 400
        assert bad_phone.json()["error"] == "bad_phone"


class TestIngestionReportsApi:
    def test_ingestion_reports_expose_counts_and_row_reasons(
        self, analytics_client: TestClient
    ) -> None:
        import asyncio

        from src.cli.ingest import run_ingestion

        asyncio.run(run_ingestion())
        unauth = analytics_client.get("/api/v1/ingestion/reports")
        assert unauth.status_code == 401
        token = _login(analytics_client, "group_viewer")
        response = analytics_client.get(
            "/api/v1/ingestion/reports",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert response.status_code == 200, response.text
        body = response.json()
        latest = body["latest"]
        assert latest is not None
        assert latest["fixed"] == 157
        assert latest["rejected"] == 2
        assert latest["undecided"] == 26
        assert latest["raw_rows"] == 185
        assert latest["accounting_ok"] is True
        assert body["fixed_changes"]
        rejected_reasons = {row["reason"] for row in body["rejected_rows"]}
        assert {"negative_total", "impossible_date"} <= rejected_reasons
        assert any(
            row["reason"] == "missing_status" for row in body["quarantined_rows"]
        )
        assert body["runs"]

    def test_tenant_scoped_viewer_cannot_read_global_ingestion_report(
        self, analytics_client: TestClient
    ) -> None:
        import asyncio

        from src.cli.ingest import run_ingestion

        asyncio.run(run_ingestion())
        token = _login(analytics_client, "auditor")
        response = analytics_client.get(
            "/api/v1/ingestion/reports",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert response.status_code == 403
        assert response.json()["error"] == "forbidden"
        assert "bytes" not in response.text


class TestProvenanceAndDecisionAudit:
    def _make_succeeded_refund(
        self,
        client: TestClient,
        offline: OfflineLlmClient,
    ) -> tuple[str, int, str]:
        tenant, phone, order_id = _create_order(
            tenant="aurora",
            item="Jamdani saree",
            total=1500,
            status="delivered",
            payment="bkash",
        )
        offline.structured_results.append(
            IntentExtraction(
                intent="refund_request",
                order_refs=[order_id],
                claim="damaged item",
            )
        )
        image_ref = _upload_image(client, tenant=tenant, phone=phone)
        quote = _post(
            client,
            _event(
                f"mny-prov-{uuid.uuid4().hex[:8]}",
                tenant,
                phone,
                1,
                f"please refund order {order_id}, it is damaged",
                image_ref=image_ref,
            ),
            headers={"X-Eval-Seam": "vision_damaged"},
        )
        assert quote["status"] == "processed"
        confirmed = _post(
            client,
            _event(f"mny-prov-yes-{uuid.uuid4().hex[:8]}", tenant, phone, 2, "yes"),
        )
        assert confirmed["status"] == "processed"
        action = _latest_request(order_id)
        _run_worker(FakeGateway())
        assert _latest_request(order_id)["status"] == "succeeded"
        decision_rows = _query(
            "SELECT d.id FROM decisions d JOIN events e ON e.id = d.event_id "
            "WHERE e.tenant_code = 'aurora' AND d.steps::text LIKE :needle "
            "ORDER BY d.id ASC LIMIT 1",
            {"needle": f"%{order_id}%"},
        )
        assert decision_rows
        return str(action["id"]), int(str(decision_rows[0][0])), order_id

    def test_refund_provenance_and_decision_audit_complete_chain(
        self, analytics_client: TestClient
    ) -> None:
        assert analytics_client.app is not None
        application = cast(Any, analytics_client.app)
        offline = application.state.llm_client
        action_id, decision_id, order_id = self._make_succeeded_refund(
            analytics_client, offline
        )
        token = _login(analytics_client, "auditor")
        headers = {"Authorization": f"Bearer {token}"}
        provenance = analytics_client.get(
            f"/api/v1/refunds/{action_id}/provenance", headers=headers
        )
        assert provenance.status_code == 200, provenance.text
        body = provenance.json()
        assert body["action_request"]["id"] == action_id
        assert body["final_state"] == "succeeded"
        assert body["order"]["order_id"] == order_id
        assert body["requesting_event"]["text"]
        assert body["requesting_event"]["message_type"] == "mixed"
        assert body["requesting_event"]["message_kinds"] == ["text", "image"]
        assert body["action_request"]["is_photo_required"] is True
        assert body["action_request"]["vision_verdict"] == "damaged"
        assert body["policy_version"]["version"] == 2
        assert body["decision"]["id"] == decision_id
        assert body["provider_calls"]
        assert body["provider_calls"][0]["outcome"] == "success"
        assert body["audit_events"]
        audit_actions = {row["action"] for row in body["audit_events"]}
        assert {"refund_request_created", "refund_transition"} <= audit_actions
        decision = analytics_client.get(
            f"/api/v1/decisions/dec_{decision_id}/audit", headers=headers
        )
        assert decision.status_code == 200, decision.text
        decision_body = decision.json()
        assert decision_body["decision"]["id"] == decision_id
        assert decision_body["event"]["event_id"]
        assert decision_body["event"]["message_type"] == "mixed"
        assert decision_body["event"]["message_kinds"] == ["text", "image"]
        assert decision_body["policy_version"]["version"] == 2
        assert any(
            str(action["id"]) == action_id
            for action in decision_body["action_requests"]
        )
        assert decision_body["audit_events"]

    def test_provenance_page_renders_the_chain_and_is_scoped(
        self, analytics_client: TestClient
    ) -> None:
        assert analytics_client.app is not None
        application = cast(Any, analytics_client.app)
        offline = application.state.llm_client
        action_id, _decision_id, order_id = self._make_succeeded_refund(
            analytics_client, offline
        )
        unauth = analytics_client.get(f"/approvals/{action_id}/provenance")
        assert unauth.status_code == 401
        auditor_token = _login(analytics_client, "auditor")
        headers = {"Authorization": f"Bearer {auditor_token}"}
        page = analytics_client.get(
            f"/approvals/{action_id}/provenance", headers=headers
        )
        assert page.status_code == 200, page.text
        assert page.headers.get("cache-control") == "no-store"
        assert "Refund provenance" in page.text
        assert order_id in page.text
        assert "Message type" in page.text
        assert "mixed · text, image" in page.text
        assert "Photo requirement" in page.text
        assert "Audit timeline" in page.text
        assert "refund_request_created" in page.text
        scoped_token = _login(analytics_client, "analyst")
        foreign = analytics_client.get(
            f"/approvals/{action_id}/provenance",
            headers={"Authorization": f"Bearer {scoped_token}"},
        )
        assert foreign.status_code == 404
        assert "not_found_in_scope" in foreign.text
        audits = _query(
            "SELECT count(*) FROM audit_events WHERE actor_id = 'analyst' "
            "AND action = 'provenance_attempt_not_found' "
            "AND payload->>'resource_id' = :resource_id",
            {"resource_id": action_id},
        )
        assert int(str(audits[0][0])) >= 1

    def test_foreign_scope_and_malformed_ids_return_404_and_audit(
        self, analytics_client: TestClient
    ) -> None:
        assert analytics_client.app is not None
        application = cast(Any, analytics_client.app)
        offline = application.state.llm_client
        action_id, decision_id, _order_id = self._make_succeeded_refund(
            analytics_client, offline
        )
        scoped_token = _login(analytics_client, "analyst")
        scoped_headers = {"Authorization": f"Bearer {scoped_token}"}
        foreign = analytics_client.get(
            f"/api/v1/refunds/{action_id}/provenance", headers=scoped_headers
        )
        assert foreign.status_code == 404
        assert foreign.json()["error"] == "not_found_in_scope"
        foreign_decision = analytics_client.get(
            f"/api/v1/decisions/{decision_id}/audit", headers=scoped_headers
        )
        assert foreign_decision.status_code == 404
        auditor_token = _login(analytics_client, "auditor")
        auditor_headers = {"Authorization": f"Bearer {auditor_token}"}
        malformed = analytics_client.get(
            "/api/v1/refunds/not-a-uuid/provenance", headers=auditor_headers
        )
        assert malformed.status_code == 404
        bad_decision = analytics_client.get(
            "/api/v1/decisions/not-a-number/audit", headers=auditor_headers
        )
        assert bad_decision.status_code == 404
        audits = _query(
            "SELECT action, actor_id FROM audit_events WHERE action IN "
            "('provenance_attempt_not_found', 'decision_audit_attempt_not_found') "
            "ORDER BY id DESC LIMIT 10",
            {},
        )
        actions = {str(row[0]) for row in audits}
        assert "provenance_attempt_not_found" in actions
        assert "decision_audit_attempt_not_found" in actions
        assert any(str(row[1]) == "analyst" for row in audits)


class TestAnalyticsPage:
    def test_analytics_page_requires_session_and_renders_cards_and_ingestion(
        self, analytics_client: TestClient
    ) -> None:
        import asyncio

        from src.cli.ingest import run_ingestion

        asyncio.run(run_ingestion())
        unauth = analytics_client.get("/analytics")
        assert unauth.status_code == 401
        token = _login(analytics_client, "group_viewer")
        page = analytics_client.get(
            "/analytics", headers={"Authorization": f"Bearer {token}"}
        )
        assert page.status_code == 200
        text_body = page.text
        assert "Analytics" in text_body
        assert "Ingestion report" in text_body
        assert "Fixed changes" in text_body
        assert "185" in text_body
        tenant_token = _login(analytics_client, "analyst")
        assert "Brand performance" in text_body
        assert "Sign out" in text_body
        tenant_page = analytics_client.get(
            "/analytics", headers={"Authorization": f"Bearer {tenant_token}"}
        )
        assert tenant_page.status_code == 200
        assert "Ingestion report is available to group scope staff." in tenant_page.text
        assert "Fixed changes" not in tenant_page.text
        assert "185" not in tenant_page.text
        window_page = analytics_client.get(
            "/analytics?window=7d", headers={"Authorization": f"Bearer {tenant_token}"}
        )
        assert window_page.status_code == 200
        assert "Window 7d" in window_page.text
        for bad_window in ("bad", "999999999999999999999d"):
            fallback_page = analytics_client.get(
                f"/analytics?window={bad_window}",
                headers={"Authorization": f"Bearer {tenant_token}"},
            )
            assert fallback_page.status_code == 200
            assert "Window 24h" in fallback_page.text
        spaced_page = analytics_client.get(
            "/analytics?window=%207d%20",
            headers={"Authorization": f"Bearer {tenant_token}"},
        )
        assert spaced_page.status_code == 200
        assert "Window 7d" in spaced_page.text
        demo = analytics_client.get("/")
        assert demo.status_code == 200
        assert "AI Agent Chat" in demo.text
        assert "Talk to your support agent" in demo.text
        assert (
            "Send a message to experience the live support agent end to end"
            in demo.text
        )
        assert "not a mock form" not in demo.text
        assert "data-theme-toggle" in demo.text
        assert "prefers-color-scheme: dark" in demo.text
        assert "chat-form" in demo.text
        css_response = analytics_client.get("/static/style.css")
        assert css_response.status_code == 200
        assert ':root[data-theme="dark"]' in css_response.text
        script_response = analytics_client.get("/static/app.js")
        assert script_response.status_code == 200
        assert "setupTheme" in script_response.text
        assert "/static/style.css?v=" in demo.text
        assert "/static/app.js?v=" in demo.text
        assert demo.headers.get("cache-control") == "no-store"
        assert 'value="+8801716252221"' in demo.text
        assert 'data-tenant="greenleaf" data-phone="+8801711000001"' in demo.text
        login = analytics_client.get("/login")
        assert login.status_code == 200
        assert "login-form" in login.text
        assert "Customer lookup" not in page.text
        assert "Customer lookup" in tenant_page.text
        tenant_viewer = analytics_client.get(
            "/analytics",
            headers={"Authorization": f"Bearer {_login(analytics_client, 'auditor')}"},
        )
        assert tenant_viewer.status_code == 200
        assert "Customer lookup" not in tenant_viewer.text
        analytics_client.cookies.clear()
        denied = analytics_client.get("/approvals")
        assert denied.status_code == 401
        assert "Access unavailable" in denied.text
