"""Integration tests for staff auth, approvals and concurrency (STF-1)."""

import asyncio
import json
import threading
import time
import uuid
from collections.abc import Iterator

import pytest
from argon2 import PasswordHasher
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from src.api.main import create_app
from src.config import get_settings
from src.infrastructure.database import build_database_url
from tests.integration.conftest import OfflineLlmClient

pytestmark = pytest.mark.integration

HASHER = PasswordHasher(time_cost=1, memory_cost=8192, parallelism=1)
PASSWORD = "correct horse battery staple"  # noqa: S105 - test only placeholder  # pragma: allowlist secret


def _query(statement: str, params: dict[str, object]) -> list[tuple[object, ...]]:
    async def run() -> list[tuple[object, ...]]:
        engine = create_async_engine(build_database_url(get_settings()))
        try:
            async with engine.begin() as connection:
                result = await connection.execute(text(statement), params)
                if not result.returns_rows:
                    return []
                return [tuple(row) for row in result.fetchall()]
        finally:
            await engine.dispose()

    return asyncio.run(run())


@pytest.fixture()
def staff_client(monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    """App lifespan with provisioned staff identities for this test only."""
    hash_value = HASHER.hash(PASSWORD)
    staff_json = json.dumps(
        [
            {
                "username": "amina",
                "role": "approver",
                "active": True,
                "password_hash": hash_value,
                "tenant_code": "aurora",
            },
            {
                "username": "viewer",
                "role": "viewer",
                "active": True,
                "password_hash": hash_value,
                "tenant_code": "aurora",
            },
            {
                "username": "root",
                "role": "admin",
                "active": True,
                "password_hash": hash_value,
            },
        ]
    )
    monkeypatch.setenv("STAFF_USERS_JSON", staff_json)
    get_settings.cache_clear()
    application = create_app()
    offline = OfflineLlmClient()
    with TestClient(application) as client:
        application.state.llm_client = offline
        yield client
    get_settings.cache_clear()


def _login(client: TestClient, username: str = "amina") -> str:
    response = client.post(
        "/api/v1/staff/session",
        json={"username": username, "password": PASSWORD},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    token: str = body["token"]
    return token


def _insert_event_and_request(
    *,
    tenant_code: str = "aurora",
    order_id: str = "ORD-2001",
    phone: str = "+8801711000001",
    amount: int = 6800,
    status: str = "pending_approval",
    is_photo_required: bool = False,
    image_reference: str | None = None,
    vision_verdict: str | None = None,
) -> str:
    action_id = str(uuid.uuid4())
    event_id = f"stf-{uuid.uuid4().hex[:12]}"
    policy_id = int(
        str(
            _query(
                "SELECT id FROM policy_versions WHERE tenant_code = :tenant ORDER BY id LIMIT 1",
                {"tenant": tenant_code},
            )[0][0]
        )
    )
    _query(
        "INSERT INTO events (tenant_code, event_id, from_phone_e164, seq, sent_at, text, status) "
        "VALUES (:tenant, :event_id, :phone, 1, now(), 'test', 'processed')",
        {"tenant": tenant_code, "event_id": event_id, "phone": phone},
    )
    event_db_id = int(
        str(
            _query(
                "SELECT id FROM events WHERE tenant_code = :tenant AND event_id = :event_id",
                {"tenant": tenant_code, "event_id": event_id},
            )[0][0]
        )
    )
    _query(
        "INSERT INTO action_requests (id, tenant_code, order_tenant_code, order_id, "
        "customer_phone_e164, type, amount_bdt, reason, status, idempotency_key, "
        "threshold_bdt, requesting_event_id, policy_version_id, is_photo_required, "
        "image_reference, vision_verdict, vision_checked_at) VALUES "
        "(CAST(:id AS uuid), :tenant, :tenant, :order_id, :phone, 'refund', :amount, "
        "'damaged_item', :status, :key, 2000, :event_db_id, :policy_id, "
        ":is_photo_required, :image_reference, CAST(:vision_verdict AS vision_verdict), "
        "CASE WHEN :vision_verdict IS NULL THEN NULL ELSE now() END)",
        {
            "id": action_id,
            "tenant": tenant_code,
            "order_id": order_id,
            "phone": phone,
            "amount": amount,
            "status": status,
            "key": f"idem-{action_id}",
            "event_db_id": event_db_id,
            "policy_id": policy_id,
            "is_photo_required": is_photo_required,
            "image_reference": image_reference,
            "vision_verdict": vision_verdict,
        },
    )
    return action_id


class TestStaffAuthentication:
    def test_login_sets_cookie_and_returns_bearer(
        self, staff_client: TestClient
    ) -> None:
        response = staff_client.post(
            "/api/v1/staff/session",
            json={"username": "amina", "password": PASSWORD},
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["username"] == "amina"
        assert body["role"] == "approver"
        assert body["tenant_code"] == "aurora"
        assert body["token"]
        set_cookie = response.headers["set-cookie"]
        assert "staff_session=" in set_cookie
        assert "HttpOnly" in set_cookie
        assert "SameSite=lax" in set_cookie or "samesite=lax" in set_cookie.lower()
        assert "password" not in response.text.lower()

    def test_bad_password_and_unknown_user_401(self, staff_client: TestClient) -> None:
        bad = staff_client.post(
            "/api/v1/staff/session",
            json={"username": "amina", "password": "wrong"},  # pragma: allowlist secret
        )
        assert bad.status_code == 401
        assert bad.json()["error"] == "unauthorized"
        unknown = staff_client.post(
            "/api/v1/staff/session",
            json={"username": f"ghost-{uuid.uuid4().hex[:8]}", "password": PASSWORD},
        )
        assert unknown.status_code == 401

    def test_login_rate_limited_after_threshold(self, staff_client: TestClient) -> None:
        username = f"nobody-{uuid.uuid4().hex[:8]}"
        for _ in range(5):
            response = staff_client.post(
                "/api/v1/staff/session",
                json={
                    "username": username,
                    "password": "wrong",  # pragma: allowlist secret
                },
            )
            assert response.status_code == 401
        limited = staff_client.post(
            "/api/v1/staff/session",
            json={
                "username": username,
                "password": "wrong",  # pragma: allowlist secret
            },
        )
        assert limited.status_code == 429
        assert limited.json()["error"] == "rate_limited"

    def test_logout_revokes_bearer_and_clears_cookie(
        self, staff_client: TestClient
    ) -> None:
        token = _login(staff_client)
        headers = {"Authorization": f"Bearer {token}"}
        logout = staff_client.delete("/api/v1/staff/session", headers=headers)
        assert logout.status_code == 200
        assert "staff_session=" in logout.headers.get("set-cookie", "")
        reused = staff_client.get("/api/v1/approvals", headers=headers)
        assert reused.status_code == 401


class TestRefundRequeue:
    def test_requeue_failed_refund_reuses_same_request_and_key(
        self, staff_client: TestClient
    ) -> None:
        action_id = _insert_event_and_request(status="failed")
        before = _query(
            "SELECT idempotency_key FROM action_requests WHERE id = CAST(:aid AS uuid)",
            {"aid": action_id},
        )
        token = _login(staff_client, "amina")
        response = staff_client.post(
            f"/api/v1/approvals/{action_id}/requeue",
            headers={"Authorization": f"Bearer {token}"},
            json={"note": "provider recovered"},
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["status"] == "provider_pending"
        assert body["attempts"] == 0
        after = _query(
            "SELECT status::text, attempts, idempotency_key FROM action_requests "
            "WHERE id = CAST(:aid AS uuid)",
            {"aid": action_id},
        )
        assert after == [("provider_pending", 0, before[0][0])]
        outbox = _query(
            "SELECT topic::text, payload->>'action_request_id' FROM outbox "
            "WHERE payload->>'action_request_id' = :aid",
            {"aid": action_id},
        )
        assert outbox == [("refund_execute", action_id)]
        audits = _query(
            "SELECT action FROM audit_events WHERE action_request_id = CAST(:aid AS uuid)",
            {"aid": action_id},
        )
        actions = {str(row[0]) for row in audits}
        assert "refund_requeued" in actions
        assert "refund_transition" in actions

    def test_requeue_non_failed_refund_returns_conflict_stale(
        self, staff_client: TestClient
    ) -> None:
        action_id = _insert_event_and_request(status="pending_approval")
        token = _login(staff_client, "amina")
        response = staff_client.post(
            f"/api/v1/approvals/{action_id}/requeue",
            headers={"Authorization": f"Bearer {token}"},
            json={},
        )
        assert response.status_code == 409
        assert response.json()["error"] == "conflict_stale"


class TestStaffProvisioningTenantScope:
    def test_startup_sync_stores_configured_tenant_code(
        self, staff_client: TestClient
    ) -> None:
        rows = _query(
            "SELECT tenant_code FROM staff_users WHERE username = :username",
            {"username": "amina"},
        )
        assert rows == [("aurora",)]


class TestRequestValidationEnvelope:
    def test_malformed_login_returns_stable_validation_envelope(
        self, staff_client: TestClient
    ) -> None:
        response = staff_client.post(
            "/api/v1/staff/session", json={"username": "amina"}
        )
        assert response.status_code == 400
        body = response.json()
        assert body["error"] == "validation_failed"
        assert body["details"]

    def test_malformed_approval_note_returns_stable_validation_envelope(
        self, staff_client: TestClient
    ) -> None:
        token = _login(staff_client)
        response = staff_client.post(
            "/api/v1/approvals/00000000-0000-0000-0000-000000000000/approve",
            headers={"Authorization": f"Bearer {token}"},
            json={"note": "x" * 501},
        )
        assert response.status_code == 400
        assert response.json()["error"] == "validation_failed"


class TestRoleGates:
    def test_staff_routes_require_session(self, staff_client: TestClient) -> None:
        assert staff_client.get("/api/v1/approvals").status_code == 401
        assert staff_client.post("/api/v1/approvals/abc/approve").status_code == 401
        assert staff_client.delete("/api/v1/staff/session").status_code == 401
        page = staff_client.get("/approvals")
        assert page.status_code == 401

    def test_viewer_forbidden_on_approvals_and_approve(
        self, staff_client: TestClient
    ) -> None:
        token = _login(staff_client, "viewer")
        headers = {"Authorization": f"Bearer {token}"}
        assert staff_client.get("/api/v1/approvals", headers=headers).status_code == 403
        assert (
            staff_client.post(
                "/api/v1/approvals/abc/approve", headers=headers
            ).status_code
            == 403
        )

    def test_cookie_authenticates_staff_page(self, staff_client: TestClient) -> None:
        _login(staff_client)
        page = staff_client.get("/approvals")
        assert page.status_code == 200
        assert "Pending refund approvals" in page.text


class TestApprovals:
    def test_queue_lists_pending_with_age_and_tenant_scope(
        self, staff_client: TestClient
    ) -> None:
        action_id = _insert_event_and_request()
        other_tenant = _insert_event_and_request(
            tenant_code="bytekart", order_id="ORD-2001", phone="+8801711000003"
        )
        token = _login(staff_client)
        response = staff_client.get(
            "/api/v1/approvals?status=pending",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert response.status_code == 200, response.text
        items = response.json()["items"]
        ids = {item["id"] for item in items}
        assert action_id in ids
        assert other_tenant not in ids
        item = next(item for item in items if item["id"] == action_id)
        assert item["order_id"] == "ORD-2001"
        assert item["amount_bdt"] == 6800
        assert item["pending_age_seconds"] >= 0
        assert item["item"] == "Jamdani saree"
        assert item["is_photo_required"] is False

    def test_approve_moves_to_provider_pipeline_with_outbox_and_audit(
        self, staff_client: TestClient
    ) -> None:
        action_id = _insert_event_and_request()
        token = _login(staff_client)
        response = staff_client.post(
            f"/api/v1/approvals/{action_id}/approve",
            headers={"Authorization": f"Bearer {token}"},
            json={"note": "verified damage"},
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["status"] == "provider_pending"
        assert body["decision"] == "approved"
        assert body["staff_username"] == "amina"
        assert body["note"] == "verified damage"
        rows = _query(
            "SELECT status FROM action_requests WHERE id = CAST(:id AS uuid)",
            {"id": action_id},
        )
        assert rows[0][0] == "provider_pending"
        approvals = _query(
            "SELECT staff_username, decision, note, request_version FROM approvals "
            "WHERE action_request_id = CAST(:id AS uuid)",
            {"id": action_id},
        )
        assert approvals == [("amina", "approved", "verified damage", 1)]
        outbox = _query(
            "SELECT topic, status FROM outbox WHERE payload->>'action_request_id' = :id",
            {"id": action_id},
        )
        assert outbox == [("refund_execute", "pending")]
        audits = _query(
            "SELECT action FROM audit_events WHERE action_request_id = CAST(:id AS uuid) "
            "ORDER BY id",
            {"id": action_id},
        )
        actions = [row[0] for row in audits]
        assert "approval_decided" in actions
        assert "refund_transition" in actions

    @pytest.mark.parametrize(
        "image_reference,vision_verdict",
        [
            (None, None),
            ("img-ref-1", "not_damaged"),
            ("img-ref-2", "uncertain"),
            ("img-ref-3", "unavailable"),
        ],
    )
    def test_approve_photo_required_needs_damaged_verdict(
        self,
        staff_client: TestClient,
        image_reference: str | None,
        vision_verdict: str | None,
    ) -> None:
        action_id = _insert_event_and_request(
            is_photo_required=True,
            image_reference=image_reference,
            vision_verdict=vision_verdict,
        )
        token = _login(staff_client)
        response = staff_client.post(
            f"/api/v1/approvals/{action_id}/approve",
            headers={"Authorization": f"Bearer {token}"},
            json={"note": "try approve"},
        )
        assert response.status_code == 409, response.text
        body = response.json()
        assert body["error"] == "conflict_photo_required"
        assert any("photo" in detail for detail in body["details"])
        rows = _query(
            "SELECT status::text FROM action_requests WHERE id = CAST(:id AS uuid)",
            {"id": action_id},
        )
        assert rows == [("pending_approval",)]
        assert _query(
            "SELECT count(*) FROM outbox WHERE payload->>'action_request_id' = :id",
            {"id": action_id},
        ) == [(0,)]
        audits = _query(
            "SELECT action FROM audit_events WHERE action_request_id = CAST(:id AS uuid)",
            {"id": action_id},
        )
        assert "approval_attempt_photo_required" in {str(row[0]) for row in audits}

    def test_approve_photo_required_with_damaged_verdict_succeeds(
        self, staff_client: TestClient
    ) -> None:
        action_id = _insert_event_and_request(
            is_photo_required=True,
            image_reference="img-ref-verified",
            vision_verdict="damaged",
        )
        token = _login(staff_client)
        response = staff_client.post(
            f"/api/v1/approvals/{action_id}/approve",
            headers={"Authorization": f"Bearer {token}"},
            json={"note": "photo verified"},
        )
        assert response.status_code == 200, response.text
        assert response.json()["status"] == "provider_pending"
        assert _query(
            "SELECT status::text FROM action_requests WHERE id = CAST(:id AS uuid)",
            {"id": action_id},
        ) == [("provider_pending",)]

    def test_approvals_page_marks_photo_required_and_disables_approve(
        self, staff_client: TestClient
    ) -> None:
        _insert_event_and_request(is_photo_required=True)
        _login(staff_client)
        page = staff_client.get("/approvals")
        assert page.status_code == 200, page.text
        assert "photo required · check needed" in page.text
        assert 'disabled aria-disabled="true"' in page.text

    def test_reject_photo_required_without_photo_still_allowed(
        self, staff_client: TestClient
    ) -> None:
        action_id = _insert_event_and_request(is_photo_required=True)
        token = _login(staff_client)
        response = staff_client.post(
            f"/api/v1/approvals/{action_id}/reject",
            headers={"Authorization": f"Bearer {token}"},
            json={"note": "no photo"},
        )
        assert response.status_code == 200, response.text
        assert response.json()["status"] == "rejected"

    def test_reject_keeps_terminal_state_and_no_outbox(
        self, staff_client: TestClient
    ) -> None:
        action_id = _insert_event_and_request()
        token = _login(staff_client)
        response = staff_client.post(
            f"/api/v1/approvals/{action_id}/reject",
            headers={"Authorization": f"Bearer {token}"},
            json={"note": "not covered"},
        )
        assert response.status_code == 200, response.text
        assert response.json()["status"] == "rejected"
        assert _query(
            "SELECT status FROM action_requests WHERE id = CAST(:id AS uuid)",
            {"id": action_id},
        ) == [("rejected",)]
        assert _query(
            "SELECT count(*) FROM outbox WHERE payload->>'action_request_id' = :id",
            {"id": action_id},
        ) == [(0,)]

    def test_approve_processed_request_refused_with_current_state(
        self, staff_client: TestClient
    ) -> None:
        action_id = _insert_event_and_request(status="approved")
        token = _login(staff_client)
        response = staff_client.post(
            f"/api/v1/approvals/{action_id}/approve",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert response.status_code == 409
        body = response.json()
        assert body["error"] == "conflict_stale"
        assert any("approved" in detail for detail in body["details"])

    def test_reject_paid_request_refused_with_explanation(
        self, staff_client: TestClient
    ) -> None:
        action_id = _insert_event_and_request(status="succeeded")
        token = _login(staff_client)
        response = staff_client.post(
            f"/api/v1/approvals/{action_id}/reject",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert response.status_code == 409
        details = " ".join(response.json()["details"])
        assert "approved or paid" in details
        assert "reversal" in details

    def test_foreign_tenant_id_returns_404_and_audits_attempt(
        self, staff_client: TestClient
    ) -> None:
        foreign_id = _insert_event_and_request(
            tenant_code="bytekart", order_id="ORD-2001", phone="+8801711000003"
        )
        token = _login(staff_client)
        response = staff_client.post(
            f"/api/v1/approvals/{foreign_id}/approve",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert response.status_code == 404
        assert response.json()["error"] == "not_found_in_scope"
        audits = _query(
            "SELECT action FROM audit_events WHERE actor_id = 'amina' "
            "AND action = 'approval_attempt_not_found'",
            {},
        )
        assert audits
        still_pending = _query(
            "SELECT status FROM action_requests WHERE id = CAST(:id AS uuid)",
            {"id": foreign_id},
        )
        assert still_pending == [("pending_approval",)]

    def test_concurrent_approvals_exactly_one_winner(
        self, staff_client: TestClient
    ) -> None:
        from src.config.enums import StaffRole
        from src.staff.approvals import (
            ApprovalDecision,
            StaleDecisionError,
            decide_refund,
        )
        from src.staff.auth import StaffPrincipal

        action_id = _insert_event_and_request()
        assert staff_client is not None
        principal = StaffPrincipal(
            username="amina",
            role=StaffRole.APPROVER,
            tenant_code="aurora",
            jti="test-jti",
            expires_at=int(time.time()) + 300,
        )
        results: list[object] = []
        barrier = threading.Barrier(2)

        def run_decision() -> None:
            engine = create_async_engine(build_database_url(get_settings()))
            barrier.wait()

            async def run() -> object:
                try:
                    return await decide_refund(
                        engine, principal, action_id, decision="approved"
                    )
                except StaleDecisionError as error:
                    return error
                finally:
                    await engine.dispose()

            results.append(asyncio.run(run()))

        threads = [threading.Thread(target=run_decision) for _ in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        winners = [item for item in results if isinstance(item, ApprovalDecision)]
        stale = [item for item in results if isinstance(item, StaleDecisionError)]
        assert len(winners) == 1
        assert len(stale) == 1
        assert stale[0].current_status == "provider_pending"
        approvals = _query(
            "SELECT count(*) FROM approvals WHERE action_request_id = CAST(:id AS uuid)",
            {"id": action_id},
        )
        assert approvals == [(1,)]
        outbox = _query(
            "SELECT count(*) FROM outbox WHERE payload->>'action_request_id' = :id",
            {"id": action_id},
        )
        assert outbox == [(1,)]

    def test_invalid_id_returns_404_and_is_audited(
        self, staff_client: TestClient
    ) -> None:
        token = _login(staff_client)
        response = staff_client.post(
            "/api/v1/approvals/not-a-uuid/approve",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert response.status_code == 404
        assert response.json()["error"] == "not_found_in_scope"
        audits = _query(
            "SELECT count(*) FROM audit_events WHERE actor_id = 'amina' "
            "AND action = 'approval_attempt_not_found' AND payload->>'action_request_id' = 'not-a-uuid'",
            {},
        )
        assert int(str(audits[0][0])) >= 1
