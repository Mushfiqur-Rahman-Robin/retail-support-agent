"""Integration tests for actions, confirmation gate, policy facts and cache (ACT-1, GRD-1, CCH-1)."""

import asyncio
import itertools
import time
import uuid
from collections.abc import Iterator
from datetime import date
from typing import Any, cast

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from src.agents.intent import IntentExtraction, IntentItem
from src.api.main import create_app
from src.cache import SemanticCache
from src.config import get_settings
from src.domain.language import Language
from src.domain.ports import EmbeddingResult
from src.domain.templates import render_template
from src.infrastructure.database import build_database_url
from src.infrastructure.redis_client import build_redis_client
from tests.integration.conftest import OfflineLlmClient

pytestmark = pytest.mark.integration

_RUN = str(int(time.time() * 1000))[-6:]
_ORDER_COUNTER = itertools.count(1)
_PHONE_COUNTER = itertools.count(1)


def _fresh_phone() -> str:
    """Return a unique valid E.164 phone per call."""
    value = int(f"{_RUN}{next(_PHONE_COUNTER):02d}") % 100_000_000
    return f"+88013{value:08d}"


def _fresh_order_id() -> str:
    """Return a unique well formed order id per call."""
    value = int(f"{_RUN}{next(_ORDER_COUNTER):03d}") % 1_000_000
    return f"ORD-9{value:05d}"


async def _db(statement: str, params: dict[str, object]) -> list[tuple[object, ...]]:
    engine = create_async_engine(build_database_url(get_settings()))
    try:
        async with engine.begin() as connection:
            result = await connection.execute(text(statement), params)
            if not result.returns_rows:
                return []
            return [tuple(row) for row in result.fetchall()]
    finally:
        await engine.dispose()


def _query(statement: str, params: dict[str, object]) -> list[tuple[object, ...]]:
    return asyncio.run(_db(statement, params))


def _create_order(
    *,
    tenant: str = "aurora",
    item: str = "Cotton kurti",
    total: int = 1500,
    status: str = "placed",
    payment: str = "card",
    phone: str | None = None,
    order_id: str | None = None,
    order_date: date | None = None,
    address: str | None = None,
) -> tuple[str, str, str]:
    """Insert one test order and return (tenant, phone, order_id)."""
    chosen_phone = phone or _fresh_phone()
    chosen_order = order_id or _fresh_order_id()
    _query(
        "INSERT INTO orders (tenant_code, order_id, phone_e164, item, qty, "
        "total_bdt, order_date, status, payment_method, address, quality_flags) "
        "VALUES (:tenant, :order_id, :phone, :item, 1, :total, :order_date, "
        ":status, :payment, :address, '{}'::jsonb)",
        {
            "tenant": tenant,
            "order_id": chosen_order,
            "phone": chosen_phone,
            "item": item,
            "total": total,
            "order_date": order_date or date(2026, 12, 20),
            "status": status,
            "payment": payment,
            "address": address,
        },
    )
    return tenant, chosen_phone, chosen_order


PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32


def _upload_image(
    client: TestClient,
    *,
    tenant: str,
    phone: str,
    content: bytes = PNG_BYTES,
) -> str:
    """Upload one tiny valid damage photo and return its reference."""
    response = client.post(
        "/api/v1/media/images",
        content=content,
        headers={
            "X-Tenant-Code": tenant,
            "X-Customer-Phone": phone,
            "Content-Type": "image/png",
        },
    )
    assert response.status_code == 200, response.text
    return str(response.json()["reference"])


def _event(
    event_id: str,
    tenant: str,
    phone: str,
    seq: int,
    text_content: str,
    sent_at: str = "2026-12-21T10:00:00+06:00",
    image_ref: str | None = None,
) -> dict[str, object]:
    payload: dict[str, object] = {
        "event_id": f"{event_id}-{uuid.uuid4().hex[:8]}",
        "tenant": tenant,
        "from": phone,
        "seq": seq,
        "sent_at": sent_at,
        "text": text_content,
    }
    if image_ref is not None:
        payload["image_ref"] = image_ref
    return payload


@pytest.fixture()
def client(offline_llm: OfflineLlmClient) -> Iterator[TestClient]:
    application = create_app()
    with TestClient(application) as test_client:
        application.state.llm_client = offline_llm
        yield test_client


def _post(
    client: TestClient,
    payload: dict[str, object],
    headers: dict[str, str] | None = None,
) -> dict[str, object]:
    response = client.post("/webhook", json=payload, headers=headers)
    assert response.status_code == 200, response.text
    body: dict[str, object] = response.json()
    return body


def _actions(body: dict[str, object]) -> list[dict[str, object]]:
    raw = body["actions"]
    assert isinstance(raw, list)
    return cast(list[dict[str, object]], raw)


def _decision(event_id: str) -> tuple[str, str, str, str]:
    rows = _query(
        "SELECT d.outcome, d.intent, d.guardrail_in, d.steps::text "
        "FROM decisions d JOIN events e ON e.id = d.event_id "
        "WHERE e.event_id = :event_id ORDER BY d.id DESC LIMIT 1",
        {"event_id": event_id},
    )
    assert rows, f"no decision for {event_id}"
    return str(rows[0][0]), str(rows[0][1]), str(rows[0][2]), str(rows[0][3])


def _script(offline_llm: OfflineLlmClient, extraction: IntentExtraction) -> None:
    offline_llm.structured_results.append(extraction)


class TestCancelAction:
    def test_cancellable_order_quotes_then_executes_once_on_affirmative(
        self, client: TestClient, offline_llm: OfflineLlmClient
    ) -> None:
        tenant, phone, order_id = _create_order(
            tenant="bytekart", item="Power bank", status="placed", payment="card"
        )
        _script(
            offline_llm,
            IntentExtraction(intent="cancel", order_refs=[order_id]),
        )
        quote = _post(
            client,
            _event(
                "act-cancel-quote", tenant, phone, 1, f"please cancel order {order_id}"
            ),
        )
        assert quote["language"] == "en"
        assert quote["status"] == "processed"
        actions = quote["actions"]
        assert isinstance(actions, list) and actions
        assert actions[0]["type"] == "cancel"
        assert actions[0]["status"] == "awaiting_confirmation"
        assert "confirm" in str(quote["reply"]).lower()
        assert "yes" in str(quote["reply"]).lower()
        status = _query(
            "SELECT status FROM orders WHERE tenant_code = :tenant AND order_id = :oid",
            {"tenant": tenant, "oid": order_id},
        )
        assert status == [("placed",)]
        confirmed = _post(
            client,
            _event("act-cancel-yes", tenant, phone, 2, "yes"),
        )
        assert confirmed["language"] == "en"
        assert "cancelled" in str(confirmed["reply"]).lower()
        assert _actions(confirmed)[0]["status"] == "cancelled"
        status = _query(
            "SELECT status FROM orders WHERE tenant_code = :tenant AND order_id = :oid",
            {"tenant": tenant, "oid": order_id},
        )
        assert status == [("cancelled",)]
        audits = _query(
            "SELECT action, actor_type FROM audit_events WHERE tenant_code = :tenant "
            "AND payload->>'order_id' = :oid ORDER BY id",
            {"tenant": tenant, "oid": order_id},
        )
        assert ("order_status_updated", "customer") in audits
        duplicate_yes = _post(
            client,
            _event("act-cancel-yes2", tenant, phone, 3, "yes"),
        )
        assert _actions(duplicate_yes) == []
        assert duplicate_yes["reply"] == render_template("polite-prompt", Language.EN)

    def test_shipped_cancel_refused_without_confirmation(
        self, client: TestClient, offline_llm: OfflineLlmClient
    ) -> None:
        tenant, phone, order_id = _create_order(
            tenant="bytekart", item="27-inch monitor", status="shipped", payment="card"
        )
        _script(offline_llm, IntentExtraction(intent="cancel", order_refs=[order_id]))
        body = _post(
            client,
            _event(
                "act-cancel-shipped",
                tenant,
                phone,
                1,
                f"please cancel order {order_id}",
            ),
        )
        assert _actions(body) == []
        assert "shipped" in str(body["reply"]).lower()
        assert "cannot be cancelled" in str(body["reply"]).lower()
        outcome, intent, _g_in, _steps = _decision(str(body["event_id"]))
        assert outcome == "refused" and intent == "cancel"
        assert "confirm" not in str(body["reply"]).lower()

    def test_aurora_cancel_policy_silence_routes_to_handover(
        self, client: TestClient, offline_llm: OfflineLlmClient
    ) -> None:
        tenant, phone, order_id = _create_order(
            tenant="aurora", item="Jamdani saree", status="placed", payment="card"
        )
        _script(offline_llm, IntentExtraction(intent="cancel", order_refs=[order_id]))
        body = _post(
            client,
            _event(
                "act-cancel-aurora", tenant, phone, 1, f"please cancel order {order_id}"
            ),
        )
        assert _actions(body)[0]["type"] == "handover"
        assert "support team" in str(body["reply"]).lower()
        rows = _query(
            "SELECT reason, state FROM handovers WHERE tenant_code = :tenant "
            "AND phone_e164 = :phone",
            {"tenant": tenant, "phone": phone},
        )
        assert rows and rows[0][0] == "policy_silent_cancel"

    def test_greenleaf_cod_cancel_allowed_before_delivery(
        self, client: TestClient, offline_llm: OfflineLlmClient
    ) -> None:
        tenant, phone, order_id = _create_order(
            tenant="greenleaf", item="Honey 500g", status="placed", payment="cod"
        )
        _script(offline_llm, IntentExtraction(intent="cancel", order_refs=[order_id]))
        quote = _post(
            client,
            _event(
                "act-cancel-gl", tenant, phone, 1, f"please cancel order {order_id}"
            ),
        )
        assert _actions(quote)[0]["status"] == "awaiting_confirmation"
        confirmed = _post(
            client,
            _event("act-cancel-gl-yes", tenant, phone, 2, "yes"),
        )
        assert _actions(confirmed)[0]["status"] == "cancelled"

    def test_already_cancelled_is_friendly_noop(
        self, client: TestClient, offline_llm: OfflineLlmClient
    ) -> None:
        tenant, phone, order_id = _create_order(
            tenant="bytekart", item="Power bank", status="cancelled", payment="card"
        )
        _script(offline_llm, IntentExtraction(intent="cancel", order_refs=[order_id]))
        body = _post(
            client,
            _event(
                "act-cancel-noop", tenant, phone, 1, f"please cancel order {order_id}"
            ),
        )
        assert "already cancelled" in str(body["reply"]).lower()
        assert _actions(body) == []

    def test_quarantined_order_cancel_fails_closed(
        self, client: TestClient, offline_llm: OfflineLlmClient
    ) -> None:
        tenant, phone, order_id = _create_order(
            tenant="bytekart", item="Power bank", status="unknown", payment="card"
        )
        _script(offline_llm, IntentExtraction(intent="cancel", order_refs=[order_id]))
        body = _post(
            client,
            _event(
                "act-cancel-unknown",
                tenant,
                phone,
                1,
                f"please cancel order {order_id}",
            ),
        )
        assert str(body["reply"]) == render_template("unknown-status", Language.EN)
        outcome, _, _, _ = _decision(str(body["event_id"]))
        assert outcome == "refused"
        status = _query(
            "SELECT status FROM orders WHERE tenant_code = :tenant AND order_id = :oid",
            {"tenant": tenant, "oid": order_id},
        )
        assert status == [("unknown",)]

    def test_declined_quote_clears_and_audits_nothing_executes(
        self, client: TestClient, offline_llm: OfflineLlmClient
    ) -> None:
        tenant, phone, order_id = _create_order(
            tenant="bytekart", item="Power bank", status="placed", payment="card"
        )
        _script(offline_llm, IntentExtraction(intent="cancel", order_refs=[order_id]))
        _post(
            client,
            _event(
                "act-cancel-dec", tenant, phone, 1, f"please cancel order {order_id}"
            ),
        )
        declined = _post(client, _event("act-cancel-dec-no", tenant, phone, 2, "no"))
        assert declined["actions"] == []
        assert "no action was taken" in str(declined["reply"]).lower()
        status = _query(
            "SELECT status FROM orders WHERE tenant_code = :tenant AND order_id = :oid",
            {"tenant": tenant, "oid": order_id},
        )
        assert status == [("placed",)]
        audits = _query(
            "SELECT count(*) FROM audit_events WHERE action = 'quote_declined' "
            "AND event_id = (SELECT id FROM events WHERE event_id = :event_id)",
            {"event_id": str(declined["event_id"])},
        )
        assert int(str(audits[0][0])) == 1

    def test_lapsed_quote_clears_on_expiry_and_re_quotes_next_time(
        self, client: TestClient, offline_llm: OfflineLlmClient
    ) -> None:
        tenant, phone, order_id = _create_order(
            tenant="bytekart", item="Power bank", status="placed", payment="card"
        )
        _script(offline_llm, IntentExtraction(intent="cancel", order_refs=[order_id]))
        _post(
            client,
            _event(
                "act-cancel-exp", tenant, phone, 1, f"please cancel order {order_id}"
            ),
        )
        _query(
            "UPDATE conversations SET pending_expires_at = now() - interval '1 minute' "
            "WHERE tenant_code = :tenant AND phone_e164 = :phone",
            {"tenant": tenant, "phone": phone},
        )
        _script(offline_llm, IntentExtraction(intent="cancel", order_refs=[order_id]))
        after = _post(
            client,
            _event(
                "act-cancel-exp-req",
                tenant,
                phone,
                2,
                f"please cancel order {order_id} again",
            ),
        )
        assert _actions(after)[0]["status"] == "awaiting_confirmation"
        audits = _query(
            "SELECT count(*) FROM audit_events WHERE action = 'quote_lapsed' "
            "AND payload::text LIKE :needle",
            {"needle": f"%{order_id}%"},
        )
        assert int(str(audits[0][0])) >= 1

    def test_cancel_requires_owned_order_and_foreign_id_leaks_nothing(
        self, client: TestClient, offline_llm: OfflineLlmClient
    ) -> None:
        tenant, _owner_phone, order_id = _create_order(
            tenant="bytekart", item="Power bank", status="placed", payment="card"
        )
        _, attacker_phone, _ = _create_order(
            tenant="bytekart", item="Power bank", status="placed", payment="card"
        )
        _script(offline_llm, IntentExtraction(intent="cancel", order_refs=[order_id]))
        body = _post(
            client,
            _event(
                "act-cancel-foreign",
                tenant,
                attacker_phone,
                1,
                f"please cancel order {order_id}",
            ),
        )
        assert str(body["reply"]) == render_template("not-found", Language.EN)
        assert _actions(body) == []


class TestAddressChangeAction:
    def test_bytekart_pre_shipping_change_stores_and_quotes_address(
        self, client: TestClient, offline_llm: OfflineLlmClient
    ) -> None:
        tenant, phone, order_id = _create_order(
            tenant="bytekart", item="Power bank", status="placed", payment="card"
        )
        _script(
            offline_llm,
            IntentExtraction(intent="address_change", order_refs=[order_id]),
        )
        body = _post(
            client,
            _event(
                "act-addr-ok",
                tenant,
                phone,
                1,
                f"change the address to House 7, Road 11, Banani for {order_id}",
            ),
        )
        assert "House 7, Road 11, Banani" in str(body["reply"])
        assert _actions(body)[0]["status"] == "updated"
        stored = _query(
            "SELECT address FROM orders WHERE tenant_code = :tenant AND order_id = :oid",
            {"tenant": tenant, "oid": order_id},
        )
        assert stored == [("House 7, Road 11, Banani",)]
        audits = _query(
            "SELECT action FROM audit_events WHERE payload->>'order_id' = :oid "
            "AND action = 'order_address_updated'",
            {"oid": order_id},
        )
        assert audits

    def test_shipped_address_change_refused_with_reason(
        self, client: TestClient, offline_llm: OfflineLlmClient
    ) -> None:
        tenant, phone, order_id = _create_order(
            tenant="bytekart", item="Power bank", status="shipped", payment="card"
        )
        _script(
            offline_llm,
            IntentExtraction(
                intent="address_change",
                order_refs=[order_id],
                address="House 7, Road 11, Banani",
            ),
        )
        body = _post(
            client,
            _event(
                "act-addr-ship",
                tenant,
                phone,
                1,
                f"please change the address for {order_id}",
            ),
        )
        assert "cannot be changed" in str(body["reply"]).lower()
        assert "shipped" in str(body["reply"]).lower()
        outcome, _, _, _ = _decision(str(body["event_id"]))
        assert outcome == "refused"

    def test_aurora_address_change_policy_silence_routes_to_handover(
        self, client: TestClient, offline_llm: OfflineLlmClient
    ) -> None:
        tenant, phone, order_id = _create_order(
            tenant="aurora", item="Cotton kurti", status="placed", payment="card"
        )
        _script(
            offline_llm,
            IntentExtraction(
                intent="address_change",
                order_refs=[order_id],
                address="House 7, Road 11, Banani",
            ),
        )
        body = _post(
            client,
            _event(
                "act-addr-aurora",
                tenant,
                phone,
                1,
                f"please change the address for {order_id}",
            ),
        )
        assert _actions(body)[0]["type"] == "handover"

    def test_unparseable_address_asks_to_resend_and_stores_nothing(
        self, client: TestClient, offline_llm: OfflineLlmClient
    ) -> None:
        tenant, phone, order_id = _create_order(
            tenant="bytekart", item="Power bank", status="placed", payment="card"
        )
        _script(
            offline_llm,
            IntentExtraction(intent="address_change", order_refs=[order_id]),
        )
        body = _post(
            client,
            _event("act-addr-bad", tenant, phone, 1, f"change address for {order_id}"),
        )
        assert "resend" in str(body["reply"]).lower()
        stored = _query(
            "SELECT address FROM orders WHERE tenant_code = :tenant AND order_id = :oid",
            {"tenant": tenant, "oid": order_id},
        )
        assert stored == [(None,)]

    def test_identical_address_is_noop_but_open_refund_does_not_block(
        self, client: TestClient, offline_llm: OfflineLlmClient
    ) -> None:
        tenant, phone, order_id = _create_order(
            tenant="bytekart",
            item="Power bank",
            status="placed",
            payment="card",
            address="House 7, Road 11, Banani",
        )
        _script(
            offline_llm,
            IntentExtraction(
                intent="address_change",
                order_refs=[order_id],
                address="House 7, Road 11, Banani",
            ),
        )
        unchanged = _post(
            client,
            _event(
                "act-addr-same",
                tenant,
                phone,
                1,
                f"please change the address for {order_id}",
            ),
        )
        assert "already" in str(unchanged["reply"]).lower()
        assert _actions(unchanged) == []
        # Add an open refund request for the same order, then change address.
        event_id = _post(
            client,
            _event("act-addr-seed", tenant, phone, 2, "hello"),
        )
        _query(
            "INSERT INTO action_requests (tenant_code, order_tenant_code, order_id, "
            "customer_phone_e164, type, amount_bdt, reason, status, idempotency_key, "
            "threshold_bdt, requesting_event_id, policy_version_id) "
            "SELECT :tenant, :tenant, :oid, :phone, 'refund', 1600, 'damaged_item', "
            "'pending_approval', :key, 2000, e.id, p.id FROM events e, policy_versions p "
            "WHERE e.event_id = :event_id AND p.tenant_code = :tenant ORDER BY p.id DESC LIMIT 1",
            {
                "tenant": tenant,
                "oid": order_id,
                "phone": phone,
                "key": f"idem-{uuid.uuid4().hex}",
                "event_id": str(event_id["event_id"]),
            },
        )
        _script(
            offline_llm,
            IntentExtraction(
                intent="address_change",
                order_refs=[order_id],
                address="House 8, Road 12, Dhanmondi",
            ),
        )
        changed = _post(
            client,
            _event(
                "act-addr-open-refund",
                tenant,
                phone,
                3,
                f"please change the address for {order_id}",
            ),
        )
        assert "House 8, Road 12, Dhanmondi" in str(changed["reply"])


class TestHandoverAndMultiIntent:
    def test_handover_creates_one_record_and_duplicate_acknowledges(
        self, client: TestClient, offline_llm: OfflineLlmClient
    ) -> None:
        tenant = "aurora"
        phone = _fresh_phone()
        _script(offline_llm, IntentExtraction(intent="handover", order_refs=[]))
        first = _post(
            client,
            _event(
                "act-hov-1",
                tenant,
                phone,
                1,
                "I want to talk to a human. This is the third time!",
            ),
        )
        assert _actions(first)[0]["type"] == "handover"
        _script(offline_llm, IntentExtraction(intent="handover", order_refs=[]))
        second = _post(
            client,
            _event("act-hov-2", tenant, phone, 2, "please talk to a human agent"),
        )
        assert _actions(second)[0]["type"] == "handover"
        rows = _query(
            "SELECT priority, state FROM handovers WHERE tenant_code = :tenant "
            "AND phone_e164 = :phone",
            {"tenant": tenant, "phone": phone},
        )
        assert len(rows) == 1
        assert rows[0][0] == "high"
        assert rows[0][1] == "open"

    def test_multi_intent_handles_every_intent_in_one_pass(
        self, client: TestClient, offline_llm: OfflineLlmClient
    ) -> None:
        tenant, phone, order_id = _create_order(
            tenant="bytekart", item="Power bank", status="placed", payment="card"
        )
        _script(
            offline_llm,
            IntentExtraction(
                intent="cancel",
                order_refs=[order_id],
                additional_intents=[
                    IntentItem(
                        intent="address_change",
                        order_refs=[order_id],
                        address="House 7, Road 11, Banani",
                    )
                ],
            ),
        )
        body = _post(
            client,
            _event(
                "act-multi",
                tenant,
                phone,
                1,
                f"cancel {order_id} and change the address to House 7, Road 11, Banani",
            ),
        )
        action_types = {action["type"] for action in _actions(body)}
        assert action_types == {"cancel", "address_change"}
        stored = _query(
            "SELECT address FROM orders WHERE tenant_code = :tenant AND order_id = :oid",
            {"tenant": tenant, "oid": order_id},
        )
        assert stored == [("House 7, Road 11, Banani",)]


class TestPolicyQuestionsAndCache:
    def test_aurora_saree_december_window_is_3_days_with_anchor_caveat(
        self, client: TestClient, offline_llm: OfflineLlmClient
    ) -> None:
        _script(offline_llm, IntentExtraction(intent="policy_question", order_refs=[]))
        body = _post(
            client,
            _event(
                "pol-saree-dec",
                "aurora",
                _fresh_phone(),
                1,
                "Can I return a saree? What is the return window in December?",
            ),
        )
        reply = str(body["reply"]).lower()
        assert "3 days" in reply
        assert "order date" in reply
        assert body["policy_version"] == "aurora-2026-11-15"

    def test_aurora_exchange_question_states_photo_required(
        self, client: TestClient, offline_llm: OfflineLlmClient
    ) -> None:
        _script(offline_llm, IntentExtraction(intent="policy_question", order_refs=[]))
        body = _post(
            client,
            _event(
                "pol-exchange-photo",
                "aurora",
                _fresh_phone(),
                1,
                "Can I exchange a damaged item?",
            ),
        )
        assert body["language"] == "en"
        reply = str(body["reply"]).lower()
        assert "exchange" in reply
        assert "photo" in reply
        assert "required" in reply
        assert "if you have one" not in reply

    def test_aurora_kurti_notice_window_is_10_days_banglish(
        self, client: TestClient, offline_llm: OfflineLlmClient
    ) -> None:
        _script(offline_llm, IntentExtraction(intent="policy_question", order_refs=[]))
        body = _post(
            client,
            _event(
                "pol-kurti-banglish",
                "aurora",
                _fresh_phone(),
                1,
                "kurti ta return korbo, koto din er moddhe korte hobe?",
            ),
        )
        assert body["language"] == "banglish"
        assert "10" in str(body["reply"])
        assert "order date" in str(body["reply"]).lower()

    def test_bytekart_warranty_never_states_duration(
        self, client: TestClient, offline_llm: OfflineLlmClient
    ) -> None:
        _script(offline_llm, IntentExtraction(intent="policy_question", order_refs=[]))
        body = _post(
            client,
            _event(
                "pol-warranty",
                "bytekart",
                _fresh_phone(),
                1,
                "Do you give 2 year warranty on the monitor?",
            ),
        )
        reply = str(body["reply"]).lower()
        assert "2" not in reply
        assert "year" not in reply
        assert "warranty" in reply
        assert "printed on the box" in reply

    def test_greenleaf_delivery_question_answers_bangla_facts(
        self, client: TestClient, offline_llm: OfflineLlmClient
    ) -> None:
        _script(offline_llm, IntentExtraction(intent="policy_question", order_refs=[]))
        body = _post(
            client,
            _event(
                "pol-delivery-bn",
                "greenleaf",
                _fresh_phone(),
                1,
                "আমার মধুর অর্ডারটা কবে আসবে?",
            ),
        )
        assert body["language"] == "bn"
        reply = str(body["reply"])
        assert "2-3" in reply and "4-6" in reply
        assert "ঢাকা" in reply

    def test_policy_question_cache_hit_sets_kpi_cache_flag_and_invalidation(
        self, client: TestClient, offline_llm: OfflineLlmClient
    ) -> None:
        class FakeEmbeddings:
            def __init__(self) -> None:
                self.calls = 0

            async def embed(self, texts: tuple[str, ...]) -> EmbeddingResult:
                self.calls += 1
                return EmbeddingResult(
                    vectors=tuple((1.0, 0.0, 0.0) for _ in texts),
                    prompt_tokens=4,
                    provider="gemini",
                    model="gemini-embedding-001",
                    latency_ms=1,
                )

        redis_client = build_redis_client(get_settings())
        embeddings = FakeEmbeddings()
        cache = SemanticCache(redis_client, get_settings(), embeddings)
        assert client.app is not None
        application = cast(Any, client.app)
        application.state.semantic_cache = cache
        application.state.cache_invalidator = cache.invalidate_tenant
        phone = _fresh_phone()
        _script(offline_llm, IntentExtraction(intent="policy_question", order_refs=[]))
        first_event = _event(
            "pol-cache-1",
            "aurora",
            phone,
            1,
            "what is the return window for a kurti?",
        )
        first = _post(client, first_event)
        _script(offline_llm, IntentExtraction(intent="policy_question", order_refs=[]))
        second_event = _event(
            "pol-cache-2",
            "aurora",
            phone,
            2,
            "tell me the return window for a kurti",
        )
        second = _post(client, second_event)
        assert second["reply"] == first["reply"]
        rows = _query(
            "SELECT e.event_id, k.cache_hit FROM kpi_messages k "
            "JOIN events e ON e.id = k.event_id "
            "WHERE e.event_id IN (:first, :second) ORDER BY k.id",
            {
                "first": str(first_event["event_id"]),
                "second": str(second_event["event_id"]),
            },
        )
        assert rows == [
            (str(first_event["event_id"]), False),
            (str(second_event["event_id"]), True),
        ]
        asyncio.run(cache.invalidate_tenant("aurora"))
        asyncio.run(redis_client.aclose())
