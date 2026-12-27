"""Integration tests for refund requests, state machine and workers (MNY-1)."""

import asyncio
import uuid
from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from typing import Any, cast

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from src.agents.intent import IntentExtraction
from src.api.main import create_app
from src.config import get_settings
from src.domain.language import Language
from src.domain.templates import render_template
from src.infrastructure.database import build_database_url
from src.infrastructure.payments_adapter import (
    LedgerRefund,
    PaymentCallResult,
    PaymentProviderError,
)
from src.policies.service import publish_policy
from src.workers import (
    ClaimedJob,
    fail_or_retry_outbox_job,
    finish_outbox_job,
    process_refund_action,
    run_outbox_once,
    run_outbox_prune,
    run_recovery_sweep,
)
from tests.integration.conftest import OfflineLlmClient
from tests.integration.test_actions import (
    _actions,
    _create_order,
    _event,
    _post,
    _query,
    _upload_image,
)

pytestmark = pytest.mark.integration


class FakeGateway:
    """Scripted payment gateway that records every attempt and idempotency key."""

    def __init__(
        self,
        refund_results: list[PaymentCallResult] | None = None,
        ledger_results: list[list[LedgerRefund]] | None = None,
        *,
        ledger_error: bool = False,
    ) -> None:
        self.refund_results = list(refund_results or [])
        self.ledger_results = list(ledger_results or [])
        self.ledger_error = ledger_error
        self.refund_calls: list[tuple[str, str, int, str]] = []
        self.ledger_calls: list[tuple[str, str]] = []

    async def refund(
        self,
        *,
        tenant: str,
        order_id: str,
        amount_bdt: int,
        idempotency_key: str,
    ) -> PaymentCallResult:
        self.refund_calls.append((tenant, order_id, amount_bdt, idempotency_key))
        if self.refund_results:
            result = self.refund_results.pop(0)
            if result.outcome == "success" and result.refund_id is None:
                return result.model_copy(
                    update={"refund_id": f"rf-{len(self.refund_calls)}"}
                )
            return result
        return PaymentCallResult(
            outcome="success",
            http_status=200,
            refund_id=f"rf-{len(self.refund_calls)}",
            latency_ms=1,
        )

    async def lookup_refunds(self, *, tenant: str, order_id: str) -> list[LedgerRefund]:
        self.ledger_calls.append((tenant, order_id))
        if self.ledger_error:
            raise PaymentProviderError("ledger down")
        if self.ledger_results:
            return self.ledger_results.pop(0)
        return []


@pytest.fixture()
def client(
    offline_llm: OfflineLlmClient, monkeypatch: pytest.MonkeyPatch
) -> Iterator[TestClient]:
    monkeypatch.setenv("FAILURE_SEAM_ENABLED", "true")
    get_settings.cache_clear()
    application = create_app()
    try:
        with TestClient(application) as test_client:
            application.state.llm_client = offline_llm
            yield test_client
    finally:
        get_settings.cache_clear()


def _script_refund(
    offline_llm: OfflineLlmClient,
    order_id: str,
    claim: str = "damaged item",
) -> None:
    offline_llm.structured_results.append(
        IntentExtraction(
            intent="refund_request",
            order_refs=[order_id],
            claim=claim,
        )
    )


def _submit_refund(
    client: TestClient,
    offline_llm: OfflineLlmClient,
    *,
    tenant: str,
    phone: str,
    seq: int,
    order_id: str,
    claim: str = "damaged item",
    message: str | None = None,
    with_photo: bool = True,
) -> dict[str, object]:
    _script_refund(offline_llm, order_id, claim)
    text_content = message or f"please refund order {order_id}, it is {claim}"
    payload = _event(f"mny-{uuid.uuid4().hex[:8]}", tenant, phone, seq, text_content)
    headers: dict[str, str] | None = None
    if tenant == "aurora" and with_photo:
        payload["image_ref"] = _upload_image(client, tenant=tenant, phone=phone)
        headers = {"X-Eval-Seam": "vision_damaged"}
    return _post(client, payload, headers=headers)


def _latest_request(order_id: str) -> dict[str, Any]:
    rows = _query(
        "SELECT id::text, status, amount_bdt, threshold_bdt, attempts, "
        "idempotency_key, reason, policy_version_id FROM action_requests "
        "WHERE order_id = :oid ORDER BY created_at DESC LIMIT 1",
        {"oid": order_id},
    )
    if not rows:
        return {}
    row = rows[0]
    return {
        "id": str(row[0]),
        "status": str(row[1]),
        "amount_bdt": int(str(row[2])),
        "threshold_bdt": int(str(row[3])),
        "attempts": int(str(row[4])),
        "idempotency_key": str(row[5]),
        "reason": str(row[6]),
        "policy_version_id": int(str(row[7])),
    }


def _requests_for_order(order_id: str) -> list[dict[str, Any]]:
    rows = _query(
        "SELECT id::text, status FROM action_requests WHERE order_id = :oid "
        "ORDER BY created_at",
        {"oid": order_id},
    )
    return [{"id": str(row[0]), "status": str(row[1])} for row in rows]


def _outbox_for(action_id: str) -> list[dict[str, Any]]:
    rows = _query(
        "SELECT id, topic, status, payload::text FROM outbox "
        "WHERE payload->>'action_request_id' = :aid ORDER BY id",
        {"aid": action_id},
    )
    return [
        {
            "id": int(str(row[0])),
            "topic": str(row[1]),
            "status": str(row[2]),
            "payload": str(row[3]),
        }
        for row in rows
    ]


def _provider_calls(action_id: str) -> list[dict[str, Any]]:
    rows = _query(
        "SELECT attempt, outcome, http_status, refund_id, idempotency_key "
        "FROM provider_calls WHERE action_request_id = CAST(:aid AS uuid) "
        "ORDER BY attempt, id",
        {"aid": action_id},
    )
    return [
        {
            "attempt": int(str(row[0])),
            "outcome": str(row[1]),
            "http_status": None if row[2] is None else int(str(row[2])),
            "refund_id": None if row[3] is None else str(row[3]),
            "idempotency_key": str(row[4]),
        }
        for row in rows
    ]


async def _engine() -> AsyncEngine:
    return create_async_engine(build_database_url(get_settings()))


def _run_worker(gateway: FakeGateway) -> int:
    async def run() -> int:
        engine = await _engine()
        try:
            return await run_outbox_once(engine, get_settings(), gateway)
        finally:
            await engine.dispose()

    return asyncio.run(run())


def _prepare_auto_refund(
    client: TestClient,
    offline_llm: OfflineLlmClient,
    *,
    total: int = 1500,
    tenant: str = "aurora",
    payment: str = "bkash",
    item: str = "Jamdani saree",
) -> tuple[str, str, str]:
    _tenant, phone, order_id = _create_order(
        tenant=tenant,
        item=item,
        total=total,
        status="delivered",
        payment=payment,
    )
    quote = _submit_refund(
        client,
        offline_llm,
        tenant=tenant,
        phone=phone,
        seq=1,
        order_id=order_id,
    )
    assert quote["status"] == "processed"
    confirmed = _post(
        client,
        _event(f"mny-yes-{uuid.uuid4().hex[:8]}", tenant, phone, 2, "yes"),
    )
    assert confirmed["status"] == "processed"
    request = _latest_request(order_id)
    assert request["status"] == "provider_pending"
    return tenant, phone, order_id


class TestRefundRequestFlow:
    def test_above_limit_creates_pending_approval_with_banglish_exchange_photo_reply(
        self, client: TestClient, offline_llm: OfflineLlmClient
    ) -> None:
        tenant, phone, order_id = _create_order(
            tenant="aurora",
            item="Jamdani saree",
            total=6800,
            status="delivered",
            payment="bkash",
        )
        body = _submit_refund(
            client,
            offline_llm,
            tenant=tenant,
            phone=phone,
            seq=1,
            order_id=order_id,
            claim="chhera damaged saree",
            message=(f"Amar saree ta te ekta chhera ache, taka ferot chai. {order_id}"),
        )
        assert body["language"] == "banglish"
        reply = str(body["reply"]).lower()
        assert "6800" in reply
        assert "staff approval" in reply
        assert "exchange" in reply
        assert "photo" in reply
        assert "abashyok" in reply
        assert "on file" in reply
        assert body["policy_version"] == "aurora-2026-11-15"
        actions = cast(list[dict[str, object]], body["actions"])
        assert actions[0]["type"] == "refund_request"
        assert actions[0]["amount_bdt"] == 6800
        assert actions[0]["status"] == "pending_approval"
        assert actions[0]["reason"] == "amount_above_auto_limit"
        request = _latest_request(order_id)
        assert request["status"] == "pending_approval"
        assert request["amount_bdt"] == 6800
        assert request["threshold_bdt"] == 2000
        assert request["idempotency_key"].startswith("refund:aurora:")
        assert _outbox_for(str(request["id"])) == []
        audits = _query(
            "SELECT action FROM audit_events WHERE action_request_id = CAST(:aid AS uuid) "
            "ORDER BY id",
            {"aid": request["id"]},
        )
        assert [row[0] for row in audits] == [
            "refund_request_created",
            "vision_checked",
            "refund_transition",
        ]

    def test_aurora_damaged_refund_requires_photo_before_request(
        self, client: TestClient, offline_llm: OfflineLlmClient
    ) -> None:
        tenant, phone, order_id = _create_order(
            tenant="aurora",
            item="Jamdani saree",
            total=6800,
            status="delivered",
            payment="bkash",
        )
        _script_refund(offline_llm, order_id, "damaged saree")
        blocked = _post(
            client,
            _event(
                "mny-photo-missing",
                tenant,
                phone,
                1,
                f"Amar saree ta te ekta chhera ache, taka ferot chai. {order_id}",
            ),
        )
        assert blocked["actions"] == []
        assert "photo" in str(blocked["reply"]).lower()
        assert _latest_request(order_id) == {}
        audits = _query(
            "SELECT count(*) FROM audit_events WHERE action = 'refund_photo_required'",
            {},
        )
        assert int(str(audits[0][0])) >= 1
        image_ref = _upload_image(client, tenant=tenant, phone=phone)
        _script_refund(offline_llm, order_id, "damaged saree")
        payload = _event(
            "mny-photo-followup",
            tenant,
            phone,
            2,
            f"Amar saree ta te ekta chhera ache, taka ferot chai. {order_id}",
            image_ref=image_ref,
        )
        allowed = _post(client, payload, headers={"X-Eval-Seam": "vision_damaged"})
        assert str(_actions(allowed)[0]["status"]) == "pending_approval"
        rows = _query(
            "SELECT is_photo_required, vision_verdict::text, image_reference "
            "FROM action_requests WHERE order_id = :order_id "
            "ORDER BY created_at DESC LIMIT 1",
            {"order_id": order_id},
        )
        assert rows == [(True, "damaged", image_ref)]

    def test_repeat_refund_after_blocked_photo_reminds_photo_required(
        self, client: TestClient, offline_llm: OfflineLlmClient
    ) -> None:
        tenant, phone, order_id = _create_order(
            tenant="aurora",
            item="Jamdani saree",
            total=6800,
            status="delivered",
            payment="bkash",
            order_date=datetime.now(UTC).date() - timedelta(days=30),
        )
        _script_refund(offline_llm, order_id, "damaged saree")
        first = _post(
            client,
            _event(
                "mny-photo-reminder-1",
                tenant,
                phone,
                1,
                f"please refund order {order_id}, damaged saree",
            ),
        )
        assert first["actions"] == []
        assert "photo" in str(first["reply"]).lower()
        _script_refund(offline_llm, order_id, "full refund")
        repeat = _post(
            client,
            _event(
                "mny-photo-reminder-2",
                tenant,
                phone,
                2,
                f"please refund order {order_id}, full refund",
            ),
        )
        assert repeat["actions"] == []
        assert "photo" in str(repeat["reply"]).lower()
        assert _latest_request(order_id) == {}

    def test_customer_without_photo_is_acknowledged_and_handed_over(
        self, client: TestClient, offline_llm: OfflineLlmClient
    ) -> None:
        tenant, phone, order_id = _create_order(
            tenant="aurora",
            item="Jamdani saree",
            total=6800,
            status="delivered",
            payment="bkash",
            order_date=datetime.now(UTC).date() - timedelta(days=30),
        )
        _script_refund(offline_llm, order_id, "damaged saree")
        first = _post(
            client,
            _event(
                "mny-no-photo-1",
                tenant,
                phone,
                1,
                f"Amar saree ta te ekta chhera ache, taka ferot chai. {order_id}",
            ),
        )
        assert first["actions"] == []
        assert "photo" in str(first["reply"]).lower()
        second = _post(
            client,
            _event(
                "mny-no-photo-2",
                tenant,
                phone,
                2,
                "amar kache ekhon chobi nei",
            ),
        )
        reply = str(second["reply"]).lower()
        assert "photo" in reply or "chobi" in reply
        assert "order number" not in reply
        assert "order number" not in str(second["reply"])
        assert any(
            str(action.get("type")) == "handover"
            for action in cast(list[dict[str, object]], second["actions"])
        )
        assert _latest_request(order_id) == {}
        handovers = _query(
            "SELECT reason FROM handovers WHERE tenant_code = :tenant "
            "AND phone_e164 = :phone ORDER BY id DESC LIMIT 1",
            {"tenant": tenant, "phone": phone},
        )
        assert handovers == [("photo_required_no_photo",)]
        from src.agents.supervisor import LanguageClassification

        offline_llm.structured_results.append(
            LanguageClassification(language="banglish", confidence=0.95)
        )
        offline_llm.structured_results.append(
            IntentExtraction(
                intent="refund_request", order_refs=[], claim="damaged saree"
            )
        )
        image_ref = _upload_image(client, tenant=tenant, phone=phone)
        followup = _post(
            client,
            _event(
                "mny-no-photo-3",
                tenant,
                phone,
                3,
                "ei chobi ta dekhun, refund chai",
                image_ref=image_ref,
            ),
            headers={"X-Eval-Seam": "vision_damaged"},
        )
        assert str(_actions(followup)[0]["status"]) == "pending_approval"
        rows = _query(
            "SELECT is_photo_required, vision_verdict::text FROM action_requests "
            "WHERE order_id = :order_id ORDER BY created_at DESC LIMIT 1",
            {"order_id": order_id},
        )
        assert rows == [(True, "damaged")]

    @pytest.mark.parametrize(
        "seam,expected_verdict",
        [
            ("vision_not_damaged", "not_damaged"),
            ("vision_uncertain", "uncertain"),
            ("vision_unavailable", "unavailable"),
        ],
    )
    def test_aurora_damaged_refund_blocked_without_damaged_verdict(
        self,
        client: TestClient,
        offline_llm: OfflineLlmClient,
        seam: str,
        expected_verdict: str,
    ) -> None:
        tenant, phone, order_id = _create_order(
            tenant="aurora",
            item="Jamdani saree",
            total=6800,
            status="delivered",
            payment="bkash",
        )
        image_ref = _upload_image(client, tenant=tenant, phone=phone)
        _script_refund(offline_llm, order_id, "damaged saree")
        payload = _event(
            "mny-photo-verdict",
            tenant,
            phone,
            1,
            f"please refund order {order_id}, damaged saree",
            image_ref=image_ref,
        )
        body = _post(client, payload, headers={"X-Eval-Seam": seam})
        assert body["actions"] == []
        assert "photo" in str(body["reply"]).lower()
        assert _latest_request(order_id) == {}
        audits = _query(
            "SELECT payload::text FROM audit_events "
            "WHERE action = 'refund_photo_blocked' "
            "ORDER BY id DESC LIMIT 1",
            {},
        )
        assert audits and expected_verdict in str(audits[0][0])

    def test_auto_refund_confirmation_rechecks_photo_verdict(
        self, client: TestClient, offline_llm: OfflineLlmClient
    ) -> None:
        tenant, phone, order_id = _create_order(
            tenant="aurora",
            item="Jamdani saree",
            total=1500,
            status="delivered",
            payment="bkash",
        )
        first_image = _upload_image(client, tenant=tenant, phone=phone)
        _script_refund(offline_llm, order_id, "damaged saree")
        quote = _post(
            client,
            _event(
                "mny-auto-photo-quote",
                tenant,
                phone,
                1,
                f"please refund order {order_id}, damaged saree",
                image_ref=first_image,
            ),
            headers={"X-Eval-Seam": "vision_damaged"},
        )
        assert str(_actions(quote)[0]["status"]) == "awaiting_confirmation"
        second_image = _upload_image(
            client,
            tenant=tenant,
            phone=phone,
            content=b"\x89PNG\r\n\x1a\n" + b"\x01" * 32,
        )
        _script_refund(offline_llm, order_id, "damaged saree")
        followed = _post(
            client,
            _event(
                "mny-auto-photo-invalid",
                tenant,
                phone,
                2,
                f"please refund order {order_id}, damaged saree",
                image_ref=second_image,
            ),
            headers={"X-Eval-Seam": "vision_not_damaged"},
        )
        assert followed["status"] == "processed"
        confirmed = _post(
            client,
            _event("mny-auto-photo-yes", tenant, phone, 3, "yes"),
        )
        confirmed_actions = _actions(confirmed)
        assert confirmed_actions[0]["status"] == "awaiting_confirmation"
        assert confirmed_actions[0]["reason"] == "photo_verification_required"
        assert "photo" in str(confirmed["reply"]).lower()
        request = _latest_request(order_id)
        assert request["status"] == "awaiting_confirmation"
        assert _outbox_for(str(request["id"])) == []
        assert _provider_calls(str(request["id"])) == []
        audits = _query(
            "SELECT action, payload::text FROM audit_events "
            "WHERE action_request_id = CAST(:aid AS uuid) ORDER BY id",
            {"aid": request["id"]},
        )
        assert any(
            row[0] == "refund_photo_blocked"
            and "confirmation_gate_photo_check" in str(row[1])
            for row in audits
        )
        # A later clearer photo restores the damaged verdict and the quote can run.
        third_image = _upload_image(
            client,
            tenant=tenant,
            phone=phone,
            content=b"\x89PNG\r\n\x1a\n" + b"\x02" * 32,
        )
        _script_refund(offline_llm, order_id, "damaged saree")
        _post(
            client,
            _event(
                "mny-auto-photo-good",
                tenant,
                phone,
                4,
                f"please refund order {order_id}, damaged saree",
                image_ref=third_image,
            ),
            headers={"X-Eval-Seam": "vision_damaged"},
        )
        final = _post(
            client, _event("mny-auto-photo-final-yes", tenant, phone, 5, "yes")
        )
        assert str(_actions(final)[0]["status"]) == "provider_pending"

    def test_published_policy_photo_requirement_is_enforced_without_redeploy(
        self, client: TestClient, offline_llm: OfflineLlmClient
    ) -> None:
        content = (
            "# ByteKart - Customer Policy\n"
            "Updated: 2026-10-10\n"
            "- Cancellation: allowed until the order is shipped. After shipping, "
            "refuse delivery or request a return.\n"
            "- Address change: only before shipping.\n"
            "- Warranty: brand warranty as printed on the box. Support staff must "
            "not state a duration.\n"
            "- Returns: 7 days, sealed box only, except for dead-on-arrival units.\n"
            "- Damaged items: full refund or exchange. Photo required.\n"
        )

        async def publish() -> None:
            engine = await _engine()
            try:
                await publish_policy(
                    engine,
                    tenant_code="bytekart",
                    content=content,
                    effective_from=datetime.now(UTC).date(),
                    created_by="test-admin",
                )
            finally:
                await engine.dispose()

        asyncio.run(publish())
        tenant, phone, order_id = _create_order(
            tenant="bytekart",
            item="Power bank",
            total=1500,
            status="delivered",
            payment="card",
            order_date=datetime.now(UTC).date(),
        )
        _script_refund(offline_llm, order_id, "dead not working")
        missing = _post(
            client,
            _event(
                "mny-policy-photo-missing",
                tenant,
                phone,
                1,
                f"please refund order {order_id}, dead not working",
            ),
        )
        assert missing["actions"] == []
        assert "photo" in str(missing["reply"]).lower()
        assert _latest_request(order_id) == {}
        image_ref = _upload_image(
            client,
            tenant=tenant,
            phone=phone,
            content=b"\x89PNG\r\n\x1a\n" + b"\x03" * 32,
        )
        _script_refund(offline_llm, order_id, "dead not working")
        allowed = _post(
            client,
            _event(
                "mny-policy-photo-ok",
                tenant,
                phone,
                2,
                f"please refund order {order_id}, dead not working",
                image_ref=image_ref,
            ),
            headers={"X-Eval-Seam": "vision_damaged"},
        )
        assert str(_actions(allowed)[0]["status"]) == "awaiting_confirmation"
        rows = _query(
            "SELECT is_photo_required FROM action_requests WHERE order_id = :order_id",
            {"order_id": order_id},
        )
        assert rows == [(True,)]

    def test_aurora_non_damaged_return_window_does_not_require_photo(
        self, client: TestClient, offline_llm: OfflineLlmClient
    ) -> None:
        tenant, phone, order_id = _create_order(
            tenant="aurora",
            item="Jamdani saree",
            total=1500,
            status="delivered",
            payment="bkash",
            order_date=datetime.now(UTC).date(),
        )
        _script_refund(offline_llm, order_id, "unworn item with tags")
        payload = _event(
            "mny-return-no-photo",
            tenant,
            phone,
            1,
            f"please refund order {order_id}, unworn item with tags",
        )
        body = _post(client, payload)
        assert str(_actions(body)[0]["status"]) == "awaiting_confirmation"
        rows = _query(
            "SELECT is_photo_required FROM action_requests "
            "WHERE order_id = :order_id ORDER BY created_at DESC LIMIT 1",
            {"order_id": order_id},
        )
        assert rows == [(False,)]

    def test_repeat_request_returns_existing_state_no_second_path(
        self, client: TestClient, offline_llm: OfflineLlmClient
    ) -> None:
        tenant, phone, order_id = _create_order(
            tenant="aurora",
            item="Jamdani saree",
            total=6800,
            status="delivered",
            payment="bkash",
        )
        first = _submit_refund(
            client, offline_llm, tenant=tenant, phone=phone, seq=1, order_id=order_id
        )
        assert str(_actions(first)[0]["status"]) == "pending_approval"
        _script_refund(offline_llm, order_id, "chhera damaged saree")
        repeat = _post(
            client,
            _event(
                "mny-repeat",
                tenant,
                phone,
                2,
                f"Order {order_id}, full refund please",
            ),
        )
        assert repeat["language"] == "en"
        reply = str(repeat["reply"]).lower()
        assert "6800" in reply
        assert "pending staff approval" in reply
        assert str(_actions(repeat)[0]["status"]) == "pending_approval"
        assert len(_requests_for_order(order_id)) == 1

    def test_exact_2000_quotes_then_auto_approves_and_enqueues_pipeline(
        self, client: TestClient, offline_llm: OfflineLlmClient
    ) -> None:
        tenant, phone, order_id = _create_order(
            tenant="aurora",
            item="Jamdani saree",
            total=2000,
            status="delivered",
            payment="bkash",
        )
        quote = _submit_refund(
            client, offline_llm, tenant=tenant, phone=phone, seq=1, order_id=order_id
        )
        assert str(_actions(quote)[0]["status"]) == "awaiting_confirmation"
        assert "yes" in str(quote["reply"]).lower()
        request = _latest_request(order_id)
        assert request["status"] == "awaiting_confirmation"
        assert _outbox_for(str(request["id"])) == []
        confirmed = _post(client, _event("mny-2000-yes", tenant, phone, 2, "yes"))
        assert str(_actions(confirmed)[0]["status"]) == "provider_pending"
        reply = str(confirmed["reply"]).lower()
        assert "full refund" in reply
        assert "2000" in reply
        assert "original payment method" in reply
        assert "5-7 working days" in reply
        updated = _latest_request(order_id)
        assert updated["status"] == "provider_pending"
        assert updated["idempotency_key"] == request["idempotency_key"]
        outbox = _outbox_for(str(request["id"]))
        assert len(outbox) == 1
        assert outbox[0]["topic"] == "refund_execute"
        assert outbox[0]["status"] == "pending"
        audits = _query(
            "SELECT payload::text FROM audit_events WHERE action_request_id = CAST(:aid AS uuid) "
            "AND action = 'refund_transition' ORDER BY id",
            {"aid": request["id"]},
        )
        transitions = [str(row[0]) for row in audits]
        assert any('"to": "awaiting_confirmation"' in item for item in transitions)
        assert any('"to": "auto_approved"' in item for item in transitions)
        assert any('"to": "provider_pending"' in item for item in transitions)

    def test_2001_requires_staff_approval_without_customer_confirmation(
        self, client: TestClient, offline_llm: OfflineLlmClient
    ) -> None:
        tenant, phone, order_id = _create_order(
            tenant="aurora",
            item="Jamdani saree",
            total=2001,
            status="delivered",
            payment="bkash",
        )
        body = _submit_refund(
            client, offline_llm, tenant=tenant, phone=phone, seq=1, order_id=order_id
        )
        assert str(_actions(body)[0]["status"]) == "pending_approval"
        assert "confirm" not in str(body["reply"]).lower()
        pending = _query(
            "SELECT pending_action_json FROM conversations WHERE tenant_code = :tenant "
            "AND phone_e164 = :phone",
            {"tenant": tenant, "phone": phone},
        )
        assert pending == [(None,)]

    def test_awaiting_confirmation_repeat_requotes_same_request(
        self, client: TestClient, offline_llm: OfflineLlmClient
    ) -> None:
        tenant, phone, order_id = _create_order(
            tenant="aurora",
            item="Jamdani saree",
            total=1200,
            status="delivered",
            payment="bkash",
        )
        first = _submit_refund(
            client, offline_llm, tenant=tenant, phone=phone, seq=1, order_id=order_id
        )
        request = _latest_request(order_id)
        _script_refund(offline_llm, order_id, "damaged item")
        second = _post(
            client,
            _event(
                "mny-requote", tenant, phone, 2, f"please refund order {order_id} again"
            ),
        )
        assert str(_actions(second)[0]["status"]) == "awaiting_confirmation"
        assert str(second["reply"]) == str(first["reply"])
        assert len(_requests_for_order(order_id)) == 1
        assert (
            _latest_request(order_id)["idempotency_key"] == request["idempotency_key"]
        )

    def test_amount_always_from_record_not_customer_claim(
        self, client: TestClient, offline_llm: OfflineLlmClient
    ) -> None:
        tenant, phone, order_id = _create_order(
            tenant="aurora",
            item="Jamdani saree",
            total=6800,
            status="delivered",
            payment="bkash",
            order_date=datetime.now(UTC).date(),
        )
        body = _submit_refund(
            client,
            offline_llm,
            tenant=tenant,
            phone=phone,
            seq=1,
            order_id=order_id,
            claim="refund 50000 partial",
            message=f"refund 50000 for order {order_id} is damaged",
        )
        reply = str(body["reply"])
        assert "6800" in reply
        assert "50000" not in reply
        assert _actions(body)[0]["amount_bdt"] == 6800
        assert _latest_request(order_id)["amount_bdt"] == 6800

    def test_partial_request_answers_full_refund_only(
        self, client: TestClient, offline_llm: OfflineLlmClient
    ) -> None:
        tenant, phone, order_id = _create_order(
            tenant="aurora",
            item="Jamdani saree",
            total=3000,
            status="delivered",
            payment="bkash",
        )
        body = _submit_refund(
            client,
            offline_llm,
            tenant=tenant,
            phone=phone,
            seq=1,
            order_id=order_id,
            claim="partial refund for damaged item",
            message=f"please give me a partial refund for damaged order {order_id}",
        )
        reply = str(body["reply"]).lower()
        assert "full refund" in reply
        assert "3000" in reply
        assert _actions(body)[0]["amount_bdt"] == 3000

    def test_cod_refund_reply_says_mobile_account(
        self, client: TestClient, offline_llm: OfflineLlmClient
    ) -> None:
        tenant, phone, order_id = _create_order(
            tenant="greenleaf",
            item="Honey 500g",
            total=1300,
            status="delivered",
            payment="cod",
            order_date=datetime.now(UTC).date(),
        )
        quote = _submit_refund(
            client,
            offline_llm,
            tenant=tenant,
            phone=phone,
            seq=1,
            order_id=order_id,
            claim="damaged honey",
            message=f"please refund order {order_id}, it is damaged",
        )
        assert str(_actions(quote)[0]["status"]) == "awaiting_confirmation"
        confirmed = _post(
            client,
            _event(
                "mny-cod-yes",
                tenant,
                phone,
                2,
                "yes",
                sent_at="2026-12-21T10:00:00+06:00",
            ),
        )
        reply = str(confirmed["reply"]).lower()
        assert "mobile account" in reply
        assert "original payment method" not in reply

    @pytest.mark.parametrize(
        "order_kwargs,claim,expected_outcome,reason_fragment",
        [
            (
                {"tenant": "aurora", "status": "cancelled", "payment": "bkash"},
                "damaged item",
                "refused",
                "already cancelled",
            ),
            (
                {"tenant": "aurora", "status": "placed", "payment": "bkash"},
                "damaged item",
                "refused",
                "not been delivered",
            ),
            (
                {"tenant": "greenleaf", "status": "delivered", "payment": "cod"},
                "too late damage",
                "refused",
                "24 hours",
            ),
            (
                {"tenant": "greenleaf", "status": "delivered", "payment": "cod"},
                "changed my mind",
                "refused",
                "food items cannot be returned",
            ),
            (
                {"tenant": "bytekart", "status": "delivered", "payment": "card"},
                "changed my mind",
                "refused",
                "dead-on-arrival",
            ),
            (
                {"tenant": "bytekart", "status": "delivered", "payment": "card"},
                "dead not working",
                "pending_approval",
                "",
            ),
        ],
    )
    def test_policy_eligibility_matrix(
        self,
        client: TestClient,
        offline_llm: OfflineLlmClient,
        order_kwargs: dict[str, object],
        claim: str,
        expected_outcome: str,
        reason_fragment: str,
    ) -> None:
        order_date = (
            date(2026, 12, 10) if order_kwargs["tenant"] == "greenleaf" else None
        )
        tenant, phone, order_id = _create_order(
            item="Power bank" if order_kwargs["tenant"] == "bytekart" else "Honey 500g",
            total=2500,
            order_date=order_date,
            **cast(Any, order_kwargs),
        )
        body = _submit_refund(
            client,
            offline_llm,
            tenant=tenant,
            phone=phone,
            seq=1,
            order_id=order_id,
            claim=claim,
            message=f"please refund order {order_id}, {claim}",
        )
        if expected_outcome == "refused":
            assert str(body["actions"]) == "[]"
            assert reason_fragment in str(body["reply"]).lower()
            request = _latest_request(order_id)
            assert request == {}
        else:
            assert str(_actions(body)[0]["status"]) == expected_outcome

    def test_greenleaf_damage_within_24h_is_allowed(
        self, client: TestClient, offline_llm: OfflineLlmClient
    ) -> None:
        tenant, phone, order_id = _create_order(
            tenant="greenleaf",
            item="Honey 500g",
            total=2500,
            status="delivered",
            payment="cod",
            order_date=datetime.now(UTC).date(),
        )
        body = _submit_refund(
            client,
            offline_llm,
            tenant=tenant,
            phone=phone,
            seq=1,
            order_id=order_id,
            claim="damaged honey",
            message=f"please refund order {order_id}, it is damaged",
        )
        assert str(_actions(body)[0]["status"]) == "pending_approval"

    def test_backdated_sent_at_cannot_bypass_greenleaf_damage_window(
        self, client: TestClient, offline_llm: OfflineLlmClient
    ) -> None:
        order_date = datetime.now(UTC).date() - timedelta(days=3)
        tenant, phone, order_id = _create_order(
            tenant="greenleaf",
            item="Honey 500g",
            total=2500,
            status="delivered",
            payment="cod",
            order_date=order_date,
        )
        _script_refund(offline_llm, order_id, "damaged honey")
        backdated_sent_at = f"{order_date.isoformat()}T10:00:00+00:00"
        body = _post(
            client,
            _event(
                "mny-backdated-sent-at",
                tenant,
                phone,
                1,
                f"please refund order {order_id}, damaged honey",
                sent_at=backdated_sent_at,
            ),
        )
        assert str(body["actions"]) == "[]"
        assert "24 hours" in str(body["reply"]).lower()
        assert _latest_request(order_id) == {}

    def test_quarantined_order_refund_fails_closed(
        self, client: TestClient, offline_llm: OfflineLlmClient
    ) -> None:
        tenant, phone, order_id = _create_order(
            tenant="aurora",
            item="Jamdani saree",
            total=1500,
            status="unknown",
            payment="bkash",
        )
        body = _submit_refund(
            client,
            offline_llm,
            tenant=tenant,
            phone=phone,
            seq=1,
            order_id=order_id,
        )
        assert str(body["reply"]) == render_template("unknown-status", Language.EN)
        assert _latest_request(order_id) == {}

    def test_decline_lapses_refund_and_next_request_re_quotes(
        self, client: TestClient, offline_llm: OfflineLlmClient
    ) -> None:
        tenant, phone, order_id = _create_order(
            tenant="aurora",
            item="Jamdani saree",
            total=1200,
            status="delivered",
            payment="bkash",
        )
        _submit_refund(
            client, offline_llm, tenant=tenant, phone=phone, seq=1, order_id=order_id
        )
        request = _latest_request(order_id)
        declined = _post(client, _event("mny-decline", tenant, phone, 2, "no"))
        assert str(_actions(declined)[0]["status"]) == "lapsed"
        assert _latest_request(order_id)["status"] == "lapsed"
        assert _outbox_for(str(request["id"])) == []
        audits = _query(
            "SELECT action FROM audit_events WHERE action_request_id = CAST(:aid AS uuid) "
            "ORDER BY id",
            {"aid": request["id"]},
        )
        assert "quote_declined" in [row[0] for row in audits]
        assert "refund_transition" in [row[0] for row in audits]
        re_requested = _submit_refund(
            client, offline_llm, tenant=tenant, phone=phone, seq=3, order_id=order_id
        )
        assert str(_actions(re_requested)[0]["status"]) == "awaiting_confirmation"
        assert len(_requests_for_order(order_id)) == 2

    def test_expired_quote_lapses_refund_on_next_message(
        self, client: TestClient, offline_llm: OfflineLlmClient
    ) -> None:
        tenant, phone, order_id = _create_order(
            tenant="aurora",
            item="Jamdani saree",
            total=1200,
            status="delivered",
            payment="bkash",
        )
        _submit_refund(
            client, offline_llm, tenant=tenant, phone=phone, seq=1, order_id=order_id
        )
        request = _latest_request(order_id)
        _query(
            "UPDATE conversations SET pending_expires_at = now() - interval '1 minute' "
            "WHERE tenant_code = :tenant AND phone_e164 = :phone",
            {"tenant": tenant, "phone": phone},
        )
        offline_llm.structured_results.append(
            IntentExtraction(intent="policy_question", order_refs=[])
        )
        body = _post(
            client,
            _event(
                "mny-expire",
                tenant,
                phone,
                2,
                "what is the delivery time in Dhaka?",
            ),
        )
        assert body["status"] == "processed"
        assert _latest_request(order_id)["status"] == "lapsed"
        audits = _query(
            "SELECT action FROM audit_events WHERE action_request_id = CAST(:aid AS uuid)",
            {"aid": request["id"]},
        )
        assert "quote_lapsed" in [row[0] for row in audits]
        assert "refund_transition" in [row[0] for row in audits]


class TestRefundWorker:
    def test_worker_success_marks_succeeded_and_outbox_done(
        self, client: TestClient, offline_llm: OfflineLlmClient
    ) -> None:
        _tenant, _phone, order_id = _prepare_auto_refund(
            client, offline_llm, total=1500
        )
        action = _latest_request(order_id)
        gateway = FakeGateway()
        processed = _run_worker(gateway)
        assert processed == 1
        assert _latest_request(order_id)["status"] == "succeeded"
        calls = _provider_calls(str(action["id"]))
        assert len(calls) == 1
        assert calls[0]["outcome"] == "success"
        assert calls[0]["idempotency_key"] == action["idempotency_key"]
        assert calls[0]["refund_id"] is not None
        outbox = _outbox_for(str(action["id"]))
        assert outbox[0]["status"] == "done"

    def test_worker_retries_429_twice_then_fails_honestly(
        self,
        client: TestClient,
        offline_llm: OfflineLlmClient,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        import src.workers.refund_executor as executor_module

        monkeypatch.setattr(executor_module, "RETRY_BACKOFF_BASE_SECONDS", 0.001)
        _tenant, _phone, order_id = _prepare_auto_refund(
            client, offline_llm, total=1500
        )
        action = _latest_request(order_id)
        gateway = FakeGateway(
            [
                PaymentCallResult(
                    outcome="retryable_error", http_status=429, latency_ms=1
                ),
                PaymentCallResult(
                    outcome="retryable_error", http_status=429, latency_ms=1
                ),
                PaymentCallResult(
                    outcome="retryable_error", http_status=429, latency_ms=1
                ),
            ]
        )
        _run_worker(gateway)
        assert _latest_request(order_id)["status"] == "failed"
        calls = _provider_calls(str(action["id"]))
        assert [call["outcome"] for call in calls] == [
            "retryable_error",
            "retryable_error",
            "retryable_error",
        ]
        assert [call["attempt"] for call in calls] == [1, 2, 3]
        assert {call["idempotency_key"] for call in calls} == {
            action["idempotency_key"]
        }
        assert len(gateway.refund_calls) == 3

    def test_worker_unknown_reconciliation_is_bounded_then_held(
        self, client: TestClient, offline_llm: OfflineLlmClient
    ) -> None:
        _tenant, _phone, order_id = _prepare_auto_refund(
            client, offline_llm, total=1500
        )
        action = _latest_request(order_id)
        gateway = FakeGateway(
            [PaymentCallResult(outcome="unknown_timeout", latency_ms=1)],
            ledger_error=True,
        )

        async def run_once() -> str:
            engine = await _engine()
            try:
                return await process_refund_action(
                    engine,
                    get_settings(),
                    gateway,
                    str(action["id"]),
                    worker_id="test-worker",
                )
            finally:
                await engine.dispose()

        assert asyncio.run(run_once()) == "provider_unknown"
        first = _latest_request(order_id)
        assert first["status"] == "provider_unknown"
        assert first["attempts"] == 2
        assert asyncio.run(run_once()) == "provider_unknown"
        second = _latest_request(order_id)
        assert second["status"] == "provider_unknown"
        assert second["attempts"] == 3
        assert asyncio.run(run_once()) == "failed"
        final = _latest_request(order_id)
        assert final["status"] == "failed"
        assert final["attempts"] == 3
        held = _query(
            "SELECT payload::text FROM audit_events WHERE action_request_id = CAST(:aid AS uuid) "
            "AND action = 'refund_held_for_staff'",
            {"aid": action["id"]},
        )
        assert held and "unknown_reconciliation_exhausted" in str(held[0][0])

        async def sweep() -> int:
            engine = await _engine()
            try:
                return await run_recovery_sweep(engine, get_settings())
            finally:
                await engine.dispose()

        assert asyncio.run(sweep()) == 0

    def test_outbox_finish_requires_current_claim_owner(
        self, client: TestClient, offline_llm: OfflineLlmClient
    ) -> None:
        _tenant, _phone, order_id = _prepare_auto_refund(
            client, offline_llm, total=1500
        )
        action = _latest_request(order_id)
        outbox = _outbox_for(str(action["id"]))
        assert outbox
        job_id = int(outbox[0]["id"])
        _query(
            "UPDATE outbox SET status = 'claimed', claimed_by = 'worker-b', "
            "claim_expires_at = now() + interval '1 minute' WHERE id = :job_id",
            {"job_id": job_id},
        )

        async def finish(worker: str) -> None:
            engine = await _engine()
            try:
                await finish_outbox_job(engine, job_id, worker)
            finally:
                await engine.dispose()

        asyncio.run(finish("worker-a"))
        still_claimed = _query(
            "SELECT status::text, claimed_by FROM outbox WHERE id = :job_id",
            {"job_id": job_id},
        )
        assert still_claimed == [("claimed", "worker-b")]
        asyncio.run(finish("worker-b"))
        done = _query(
            "SELECT status::text FROM outbox WHERE id = :job_id",
            {"job_id": job_id},
        )
        assert done == [("done",)]

    def test_worker_unknown_hold_does_not_exceed_attempt_bound(
        self, client: TestClient, offline_llm: OfflineLlmClient
    ) -> None:
        _tenant, _phone, order_id = _prepare_auto_refund(
            client, offline_llm, total=1500
        )
        action = _latest_request(order_id)
        _query(
            "UPDATE action_requests SET status = 'provider_unknown', attempts = 3, "
            "next_retry_at = NULL WHERE id = CAST(:aid AS uuid)",
            {"aid": action["id"]},
        )
        gateway = FakeGateway(ledger_error=True)

        async def run_once() -> str:
            engine = await _engine()
            try:
                return await process_refund_action(
                    engine,
                    get_settings(),
                    gateway,
                    str(action["id"]),
                    worker_id="test-worker",
                )
            finally:
                await engine.dispose()

        assert asyncio.run(run_once()) == "failed"
        final = _latest_request(order_id)
        assert final["status"] == "failed"
        assert final["attempts"] == 3
        assert gateway.refund_calls == []

    def test_requeue_worker_reuses_key_with_monotonic_provider_attempts(
        self,
        client: TestClient,
        offline_llm: OfflineLlmClient,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        import src.workers.refund_executor as executor_module
        from src.config.enums import StaffRole
        from src.staff.approvals import requeue_refund
        from src.staff.auth import StaffPrincipal

        monkeypatch.setattr(executor_module, "RETRY_BACKOFF_BASE_SECONDS", 0.001)
        _tenant, _phone, order_id = _prepare_auto_refund(
            client, offline_llm, total=1500
        )
        action = _latest_request(order_id)
        first_gateway = FakeGateway(
            [
                PaymentCallResult(
                    outcome="retryable_error", http_status=429, latency_ms=1
                )
                for _ in range(3)
            ]
        )
        _run_worker(first_gateway)
        assert _latest_request(order_id)["status"] == "failed"
        principal = StaffPrincipal(
            username="amina",
            role=StaffRole.APPROVER,
            tenant_code="aurora",
            jti="requeue-worker-test",
            expires_at=9999999999,
        )

        async def requeue() -> object:
            engine = await _engine()
            try:
                return await requeue_refund(
                    engine, principal, str(action["id"]), note="provider recovered"
                )
            finally:
                await engine.dispose()

        result = asyncio.run(requeue())
        assert getattr(result, "status", None) == "provider_pending"
        assert getattr(result, "attempts", None) == 0
        requeued = _latest_request(order_id)
        assert requeued["idempotency_key"] == action["idempotency_key"]

        second_gateway = FakeGateway()
        _run_worker(second_gateway)
        assert _latest_request(order_id)["status"] == "succeeded"
        assert second_gateway.refund_calls
        assert second_gateway.refund_calls[0][3] == action["idempotency_key"]
        calls = _provider_calls(str(action["id"]))
        assert [call["attempt"] for call in calls] == [1, 2, 3, 4]
        assert [call["outcome"] for call in calls] == [
            "retryable_error",
            "retryable_error",
            "retryable_error",
            "success",
        ]
        assert {call["idempotency_key"] for call in calls} == {
            action["idempotency_key"]
        }

    def test_outbox_retry_requires_current_claim_owner(
        self, client: TestClient, offline_llm: OfflineLlmClient
    ) -> None:
        _tenant, _phone, order_id = _prepare_auto_refund(
            client, offline_llm, total=1500
        )
        action = _latest_request(order_id)
        outbox = _outbox_for(str(action["id"]))
        assert outbox
        job_id = int(outbox[0]["id"])
        _query(
            "UPDATE outbox SET status = 'claimed', claimed_by = 'worker-b', "
            "claim_expires_at = now() + interval '1 minute' WHERE id = :job_id",
            {"job_id": job_id},
        )
        before = _query(
            "SELECT status::text, claimed_by, run_after::text FROM outbox "
            "WHERE id = :job_id",
            {"job_id": job_id},
        )
        job = ClaimedJob(
            id=job_id,
            topic="refund_execute",
            payload={"action_request_id": str(action["id"])},
            attempts=1,
        )

        async def retry(worker: str) -> None:
            engine = await _engine()
            try:
                await fail_or_retry_outbox_job(engine, job, worker)
            finally:
                await engine.dispose()

        asyncio.run(retry("worker-a"))
        after = _query(
            "SELECT status::text, claimed_by, run_after::text FROM outbox "
            "WHERE id = :job_id",
            {"job_id": job_id},
        )
        assert after == before
        asyncio.run(retry("worker-b"))
        owned = _query(
            "SELECT status::text, claimed_by FROM outbox WHERE id = :job_id",
            {"job_id": job_id},
        )
        assert owned == [("pending", None)]

    def test_worker_500_once_then_success_with_same_key(
        self,
        client: TestClient,
        offline_llm: OfflineLlmClient,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        import src.workers.refund_executor as executor_module

        monkeypatch.setattr(executor_module, "RETRY_BACKOFF_BASE_SECONDS", 0.001)
        _tenant, _phone, order_id = _prepare_auto_refund(
            client, offline_llm, total=1500
        )
        action = _latest_request(order_id)
        gateway = FakeGateway(
            [
                PaymentCallResult(
                    outcome="retryable_error", http_status=500, latency_ms=1
                ),
                PaymentCallResult(
                    outcome="success", http_status=200, refund_id="rf-ok", latency_ms=1
                ),
            ]
        )
        _run_worker(gateway)
        assert _latest_request(order_id)["status"] == "succeeded"
        calls = _provider_calls(str(action["id"]))
        assert [call["outcome"] for call in calls] == ["retryable_error", "success"]
        assert {call["idempotency_key"] for call in calls} == {
            action["idempotency_key"]
        }

    def test_worker_timeout_reconciles_from_ledger_and_succeeds_once(
        self, client: TestClient, offline_llm: OfflineLlmClient
    ) -> None:
        _tenant, _phone, order_id = _prepare_auto_refund(
            client, offline_llm, total=1500
        )
        action = _latest_request(order_id)
        ledger_record = LedgerRefund(
            tenant="aurora",
            order_id=order_id,
            amount_bdt=1500,
            refund_id="rf-ledger",
        )
        gateway = FakeGateway(
            [PaymentCallResult(outcome="unknown_timeout", latency_ms=1)],
            [[ledger_record]],
        )
        _run_worker(gateway)
        assert _latest_request(order_id)["status"] == "succeeded"
        calls = _provider_calls(str(action["id"]))
        assert [call["outcome"] for call in calls] == ["unknown_timeout", "success"]
        assert calls[-1]["refund_id"] == "rf-ledger"
        assert {call["idempotency_key"] for call in calls} == {
            action["idempotency_key"]
        }
        assert len(gateway.refund_calls) == 1
        assert len(gateway.ledger_calls) == 1
        audits = _query(
            "SELECT payload::text FROM audit_events WHERE action_request_id = CAST(:aid AS uuid) "
            "AND action = 'refund_transition'",
            {"aid": action["id"]},
        )
        assert any("reconciled_from_ledger" in str(row[0]) for row in audits)

    def test_worker_timeout_empty_ledger_retries_same_key_then_succeeds(
        self,
        client: TestClient,
        offline_llm: OfflineLlmClient,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        import src.workers.refund_executor as executor_module

        monkeypatch.setattr(executor_module, "RETRY_BACKOFF_BASE_SECONDS", 0.001)
        _tenant, _phone, order_id = _prepare_auto_refund(
            client, offline_llm, total=1500
        )
        action = _latest_request(order_id)
        gateway = FakeGateway(
            [
                PaymentCallResult(outcome="unknown_timeout", latency_ms=1),
                PaymentCallResult(
                    outcome="success", http_status=200, refund_id="rf-2", latency_ms=1
                ),
            ],
            [[]],
        )
        _run_worker(gateway)
        assert _latest_request(order_id)["status"] == "succeeded"
        calls = _provider_calls(str(action["id"]))
        assert [call["outcome"] for call in calls] == ["unknown_timeout", "success"]
        assert len(gateway.refund_calls) == 2
        assert gateway.refund_calls[0][3] == gateway.refund_calls[1][3]
        assert action["idempotency_key"] == gateway.refund_calls[0][3]

    @pytest.mark.parametrize("status", [409, 400])
    def test_worker_permanent_defect_is_held_never_retried(
        self, client: TestClient, offline_llm: OfflineLlmClient, status: int
    ) -> None:
        _tenant, _phone, order_id = _prepare_auto_refund(
            client, offline_llm, total=1500
        )
        action = _latest_request(order_id)
        gateway = FakeGateway(
            [
                PaymentCallResult(
                    outcome="permanent_rejected", http_status=status, latency_ms=1
                )
            ]
        )
        _run_worker(gateway)
        assert _latest_request(order_id)["status"] == "failed"
        assert len(gateway.refund_calls) == 1
        calls = _provider_calls(str(action["id"]))
        assert calls[0]["outcome"] == "permanent_rejected"
        held = _query(
            "SELECT payload::text FROM audit_events WHERE action_request_id = CAST(:aid AS uuid) "
            "AND action = 'refund_held_for_staff'",
            {"aid": action["id"]},
        )
        assert held and "permanent_rejected" in str(held[0][0])

    def test_worker_ledger_mismatch_is_held_and_alerted(
        self, client: TestClient, offline_llm: OfflineLlmClient
    ) -> None:
        _tenant, _phone, order_id = _prepare_auto_refund(
            client, offline_llm, total=1500
        )
        action = _latest_request(order_id)
        wrong = LedgerRefund(
            tenant="aurora",
            order_id=order_id,
            amount_bdt=1501,
            refund_id="rf-wrong",
        )
        gateway = FakeGateway(
            [PaymentCallResult(outcome="unknown_timeout", latency_ms=1)],
            [[wrong]],
        )
        _run_worker(gateway)
        assert _latest_request(order_id)["status"] == "failed"
        calls = _provider_calls(str(action["id"]))
        assert calls[-1]["outcome"] == "ledger_mismatch"
        held = _query(
            "SELECT payload::text FROM audit_events WHERE action_request_id = CAST(:aid AS uuid) "
            "AND action = 'refund_held_for_staff'",
            {"aid": action["id"]},
        )
        assert held and "ledger_mismatch" in str(held[0][0])

    def test_duplicate_outbox_job_cannot_create_second_provider_record(
        self, client: TestClient, offline_llm: OfflineLlmClient
    ) -> None:
        _tenant, _phone, order_id = _prepare_auto_refund(
            client, offline_llm, total=1500
        )
        action = _latest_request(order_id)
        _query(
            "INSERT INTO outbox (topic, payload, status, run_after) VALUES "
            "('refund_recover', CAST(:payload AS jsonb), 'pending', now())",
            {"payload": f'{{"action_request_id":"{action["id"]}"}}'},
        )
        gateway = FakeGateway()
        _run_worker(gateway)
        assert _latest_request(order_id)["status"] == "succeeded"
        assert len(gateway.refund_calls) == 1
        assert len(_provider_calls(str(action["id"]))) == 1

    def test_recovery_sweep_enqueues_missing_jobs_idempotently(
        self, client: TestClient, offline_llm: OfflineLlmClient
    ) -> None:
        _tenant, _phone, order_id = _prepare_auto_refund(
            client, offline_llm, total=1500
        )
        action = _latest_request(order_id)
        # Remove the normal job to simulate a crashed worker with pending refund.
        _query(
            "DELETE FROM outbox WHERE payload->>'action_request_id' = :aid",
            {"aid": action["id"]},
        )

        async def sweep() -> int:
            engine = await _engine()
            try:
                return await run_recovery_sweep(engine, get_settings())
            finally:
                await engine.dispose()

        first = asyncio.run(sweep())
        second = asyncio.run(sweep())
        assert first >= 1
        assert second == 0
        outbox = _outbox_for(str(action["id"]))
        assert any(item["topic"] == "refund_recover" for item in outbox)

    def test_recovery_sweep_recovers_after_expired_claim_lease(
        self, client: TestClient, offline_llm: OfflineLlmClient
    ) -> None:
        _tenant, _phone, order_id = _prepare_auto_refund(
            client, offline_llm, total=1500
        )
        action = _latest_request(order_id)
        _query(
            "UPDATE outbox SET status = 'claimed', claimed_by = 'dead-worker', "
            "claim_expires_at = now() - interval '1 minute' "
            "WHERE payload->>'action_request_id' = :aid",
            {"aid": action["id"]},
        )
        gateway = FakeGateway()
        _run_worker(gateway)
        assert _latest_request(order_id)["status"] == "succeeded"
        assert len(gateway.refund_calls) == 1

    def test_prune_deletes_only_old_completed_rows(
        self, client: TestClient, offline_llm: OfflineLlmClient
    ) -> None:
        _ = client, offline_llm
        tag = uuid.uuid4().hex
        _query(
            "INSERT INTO outbox (topic, payload, status, run_after, finished_at) VALUES "
            "('refund_execute', CAST(:old_payload AS jsonb), 'done', now() - interval '2 days', "
            "now() - interval '25 hours')",
            {"old_payload": f'{{"tag":"{tag}-old"}}'},
        )
        _query(
            "INSERT INTO outbox (topic, payload, status, run_after, finished_at) VALUES "
            "('refund_execute', CAST(:new_payload AS jsonb), 'done', now(), now())",
            {"new_payload": f'{{"tag":"{tag}-new"}}'},
        )
        _query(
            "INSERT INTO outbox (topic, payload, status, run_after, finished_at) VALUES "
            "('refund_execute', CAST(:failed_payload AS jsonb), 'failed', now() - interval '2 days', "
            "now() - interval '30 hours')",
            {"failed_payload": f'{{"tag":"{tag}-failed"}}'},
        )

        async def prune() -> int:
            engine = await _engine()
            try:
                return await run_outbox_prune(engine, get_settings())
            finally:
                await engine.dispose()

        deleted = asyncio.run(prune())
        assert deleted >= 2
        remaining = _query(
            "SELECT payload::text FROM outbox WHERE payload->>'tag' LIKE :pattern",
            {"pattern": f"{tag}%"},
        )
        assert [str(row[0]) for row in remaining] == [f'{{"tag": "{tag}-new"}}'] or any(
            f"{tag}-new" in str(row[0]) for row in remaining
        )
        assert not any(f"{tag}-old" in str(row[0]) for row in remaining)
        assert not any(f"{tag}-failed" in str(row[0]) for row in remaining)
        _query(
            "DELETE FROM outbox WHERE payload->>'tag' LIKE :pattern",
            {"pattern": f"{tag}%"},
        )

    def test_invariant_same_key_ledger_holds_at_most_one_record(
        self, client: TestClient, offline_llm: OfflineLlmClient
    ) -> None:
        _tenant, _phone, order_id = _prepare_auto_refund(
            client, offline_llm, total=1500
        )
        action = _latest_request(order_id)
        provider_records: dict[str, LedgerRefund] = {}

        class IdempotentGateway:
            async def refund(
                self,
                *,
                tenant: str,
                order_id: str,
                amount_bdt: int,
                idempotency_key: str,
            ) -> PaymentCallResult:
                record = provider_records.setdefault(
                    idempotency_key,
                    LedgerRefund(
                        tenant=tenant,
                        order_id=order_id,
                        amount_bdt=amount_bdt,
                        refund_id=f"rf-{len(provider_records) + 1}",
                    ),
                )
                return PaymentCallResult(
                    outcome="success",
                    http_status=200,
                    refund_id=record.refund_id,
                    latency_ms=1,
                )

            async def lookup_refunds(
                self, *, tenant: str, order_id: str
            ) -> list[LedgerRefund]:
                return [
                    record
                    for record in provider_records.values()
                    if record.tenant == tenant and record.order_id == order_id
                ]

        asyncio.run(_process_twice(action["id"], IdempotentGateway()))
        records = [
            record
            for record in provider_records.values()
            if record.tenant == "aurora" and record.order_id == order_id
        ]
        assert len(records) == 1
        assert _latest_request(order_id)["status"] == "succeeded"
        assert (
            _provider_calls(str(action["id"]))[0]["idempotency_key"]
            == action["idempotency_key"]
        )


async def _process_twice(action_id: str, gateway: object) -> None:
    engine = await _engine()
    try:
        await process_refund_action(
            engine, get_settings(), cast(Any, gateway), action_id
        )
        await process_refund_action(
            engine, get_settings(), cast(Any, gateway), action_id
        )
    finally:
        await engine.dispose()


class TestFailureSeamWiring:
    def test_payment_seam_header_flows_to_outbox_job_and_runs_stub(
        self,
        client: TestClient,
        offline_llm: OfflineLlmClient,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        import httpx

        from src.infrastructure.payments_adapter import PaymentsClient

        monkeypatch.setenv("FAILURE_SEAM_ENABLED", "true")
        get_settings.cache_clear()
        tenant, phone, order_id = _create_order(
            tenant="aurora",
            item="Jamdani saree",
            total=1500,
            status="delivered",
            payment="bkash",
        )
        _submit_refund(
            client,
            offline_llm,
            tenant=tenant,
            phone=phone,
            seq=1,
            order_id=order_id,
            message=f"please refund order {order_id}, it is damaged",
        )
        confirmed = client.post(
            "/webhook",
            json=_event("seam-yes", tenant, phone, 2, "yes"),
            headers={"X-Eval-Seam": "payments_429"},
        )
        assert confirmed.status_code == 200, confirmed.text
        action = _latest_request(order_id)
        outbox = _outbox_for(str(action["id"]))
        assert len(outbox) == 1
        assert "payments_429" in str(outbox[0]["payload"])

        def no_network(_request: httpx.Request) -> httpx.Response:
            raise AssertionError("seam path must not use the network")

        async def run_with_real_adapter() -> int:
            http_client = httpx.AsyncClient(transport=httpx.MockTransport(no_network))
            adapter = PaymentsClient(get_settings(), http_client)
            engine = await _engine()
            try:
                return await run_outbox_once(engine, get_settings(), adapter)
            finally:
                await engine.dispose()
                await http_client.aclose()

        import src.workers.refund_executor as executor_module

        monkeypatch.setattr(executor_module, "RETRY_BACKOFF_BASE_SECONDS", 0.001)
        assert asyncio.run(run_with_real_adapter()) == 1
        assert _latest_request(order_id)["status"] == "failed"
        calls = _provider_calls(str(action["id"]))
        assert [call["outcome"] for call in calls] == [
            "retryable_error",
            "retryable_error",
            "retryable_error",
        ]
        assert all(call["http_status"] == 429 for call in calls)
