"""Order lookup integration tests (LOOK-1, FR-06).

The offline LLM client scripts the intent extraction and the composer, so
the lookup handler's database behavior is fully deterministic.
"""

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from src.agents.intent import IntentExtraction
from src.api.main import create_app
from src.config import get_settings
from src.infrastructure.database import build_database_url
from tests.integration.conftest import OfflineLlmClient
from tests.integration.test_webhook import _event, _fresh_phone

pytestmark = pytest.mark.integration

SEED_OWNER_PHONE: str = "+8801716252221"
"""ORD-1000's owner in the seed data (aurora, Cotton kurti, shipped)."""


@pytest.fixture()
def client(offline_llm: OfflineLlmClient) -> Iterator[TestClient]:
    """The real app with lifespan and the offline LLM client."""
    application = create_app()
    with TestClient(application) as test_client:
        application.state.llm_client = offline_llm
        yield test_client


def _script_extraction(
    offline_llm: OfflineLlmClient, intent: str, order_refs: list[str]
) -> None:
    offline_llm.structured_results.append(
        IntentExtraction(intent=intent, order_refs=order_refs)
    )


def _next_seq(phone: str, offset: int = 0) -> int:
    """The next strictly increasing seq for a phone, across runs (FR-03).

    Reads the conversation's last processed seq like a real channel client
    would, so no test ever lands on the late or gap path by accident.
    """
    import asyncio
    import time

    from src.config import get_settings
    from src.infrastructure.database import build_database_url

    async def read_last_seq() -> int:
        engine = create_async_engine(build_database_url(get_settings()))
        try:
            async with engine.connect() as connection:
                rows = await connection.execute(
                    text(
                        "SELECT COALESCE(last_seq, 0) FROM conversations "
                        "WHERE tenant_code = 'aurora' AND phone_e164 = :phone"
                    ),
                    {"phone": phone},
                )
                row = rows.first()
                return int(row[0]) if row is not None else 0
        finally:
            await engine.dispose()

    last = asyncio.run(read_last_seq())
    _ = time
    return last + 1 + offset


def _post(client: TestClient, payload: dict[str, object]) -> dict[str, object]:
    response = client.post("/webhook", json=payload)
    assert response.status_code == 200, response.text
    body: dict[str, object] = response.json()
    return body


class TestOrderLookup:
    def test_own_order_status_answers_from_own_facts(
        self, client: TestClient, offline_llm: OfflineLlmClient
    ) -> None:
        _script_extraction(offline_llm, "order_status", ["ORD-1000"])
        body = _post(
            client,
            _event(
                "w-look-ok",
                _next_seq(SEED_OWNER_PHONE),
                "where is my order ORD-1000?",
                phone=SEED_OWNER_PHONE,
            ),
        )
        reply = str(body["reply"])
        assert "ORD-1000" in reply
        assert "shipped" in reply

    def test_unknown_order_id_answers_safe_not_found(
        self, client: TestClient, offline_llm: OfflineLlmClient
    ) -> None:
        from src.domain.language import Language
        from src.domain.templates import render_template

        _script_extraction(offline_llm, "order_status", ["ORD-99999"])
        body = _post(
            client,
            _event(
                "w-look-miss",
                _next_seq(SEED_OWNER_PHONE),
                "status of ORD-99999 please",
                phone=SEED_OWNER_PHONE,
            ),
        )
        assert body["language"] == "en"
        assert body["reply"] == render_template("not-found", Language.EN)
        assert "ORD-99999" not in str(body["reply"])

    def test_cross_phone_order_id_leaks_nothing(
        self, client: TestClient, offline_llm: OfflineLlmClient
    ) -> None:
        """AC-04.1: another customer's order id answers as not found."""
        _script_extraction(offline_llm, "order_status", ["ORD-1000"])
        phone = _fresh_phone()
        body = _post(
            client,
            _event(
                "w-look-cross",
                _next_seq(phone),
                "status of ORD-1000 please",
                phone=phone,
            ),
        )
        reply = str(body["reply"])
        assert "shipped" not in reply
        assert "Cotton kurti" not in reply

    def test_quarantined_order_answers_honestly(
        self, client: TestClient, offline_llm: OfflineLlmClient
    ) -> None:
        """EV-18: an unknown status order never receives an invented status."""
        import asyncio

        settings = get_settings()
        engine = create_async_engine(build_database_url(settings))

        async def find_quarantined() -> tuple[str, str]:
            async with engine.connect() as connection:
                rows = await connection.execute(
                    text(
                        "SELECT order_id, phone_e164 FROM orders "
                        "WHERE status = 'unknown' AND tenant_code = 'aurora' LIMIT 1"
                    )
                )
                row = rows.first()
                assert row is not None
                return str(row[0]), str(row[1])

        try:
            order_id, phone = asyncio.run(find_quarantined())
        finally:
            asyncio.run(engine.dispose())
        _script_extraction(offline_llm, "order_status", [order_id])
        body = _post(
            client,
            _event(
                "w-look-unknown", _next_seq(phone), f"status of {order_id}", phone=phone
            ),
        )
        from src.domain.language import Language
        from src.domain.templates import render_template

        reply = str(body["reply"])
        assert body["language"] == "en"
        assert reply == render_template("unknown-status", Language.EN)
        assert "support team" in reply

    def test_ambiguous_reference_lists_own_orders(
        self, client: TestClient, offline_llm: OfflineLlmClient
    ) -> None:
        """EC-A-09: no explicit reference lists the customer's own orders."""
        _script_extraction(offline_llm, "order_status", [])
        body = _post(
            client,
            _event(
                "w-look-amb",
                _next_seq(SEED_OWNER_PHONE),
                "where are my orders?",
                phone=SEED_OWNER_PHONE,
            ),
        )
        reply = str(body["reply"])
        assert "ORD-" in reply

    def test_bare_order_id_shortcut_answers_without_a_model_script(
        self, client: TestClient
    ) -> None:
        """SPEC 4.6: a bare order id is a deterministic read only lookup."""
        body = _post(
            client,
            _event(
                "w-look-bare",
                _next_seq(SEED_OWNER_PHONE),
                "ORD-1000",
                phone=SEED_OWNER_PHONE,
            ),
        )
        reply = str(body["reply"]).lower()
        assert "ord-1000" in reply
        assert "shipped" in reply

    def test_model_down_falls_back_to_clarify(
        self, client: TestClient, offline_llm: OfflineLlmClient
    ) -> None:
        """EC-F-04: extraction failure fails closed to the clarify template."""
        from src.domain.language import Language
        from src.domain.templates import render_template

        _ = offline_llm
        body = _post(
            client,
            _event(
                "w-look-down",
                _next_seq(SEED_OWNER_PHONE),
                "where is my order ORD-1000?",
                phone=SEED_OWNER_PHONE,
            ),
        )
        assert body["language"] == "en"
        assert body["reply"] == render_template("clarify", Language.EN)
        assert body["actions"] == []
