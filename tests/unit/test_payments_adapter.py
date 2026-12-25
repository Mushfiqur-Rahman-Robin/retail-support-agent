"""Unit tests for the payment provider adapter and failure seam (MNY-1)."""

import json
from collections.abc import Callable

import httpx
import pytest

from src.config import Settings
from src.domain.failure_seam import failure_seam_session
from src.infrastructure.payments_adapter import (
    PaymentProviderError,
    PaymentsClient,
)


def _client(
    make_settings: Callable[..., Settings],
    handler: Callable[[httpx.Request], httpx.Response],
) -> PaymentsClient:
    settings = make_settings(PAYMENTS_BASE_URL="http://payments.test")
    http_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return PaymentsClient(settings, http_client)


def _refund_body(tenant: str = "aurora", order_id: str = "ORD-1") -> bytes:
    return json.dumps(
        {
            "tenant": tenant,
            "order_id": order_id,
            "amount_bdt": 1200,
            "refund_id": "rf-1",
        }
    ).encode()


class TestRefundClassification:
    async def test_success_200_parses_and_sends_idempotency_key(
        self, make_settings: Callable[..., Settings]
    ) -> None:
        seen: list[httpx.Request] = []

        def handler(request: httpx.Request) -> httpx.Response:
            seen.append(request)
            return httpx.Response(200, json=json.loads(_refund_body()))

        adapter = _client(make_settings, handler)
        result = await adapter.refund(
            tenant="aurora",
            order_id="ORD-1",
            amount_bdt=1200,
            idempotency_key="key-123",
        )
        assert result.outcome == "success"
        assert result.http_status == 200
        assert result.refund_id == "rf-1"
        assert seen[0].headers["Idempotency-Key"] == "key-123"
        assert json.loads(seen[0].content) == {
            "tenant": "aurora",
            "order_id": "ORD-1",
            "amount_bdt": 1200,
        }
        assert seen[0].extensions.get("timeout") is not None
        await adapter._client.aclose()

    @pytest.mark.parametrize("status", [429, 500, 502, 503, 504])
    async def test_retryable_statuses_classified(
        self, make_settings: Callable[..., Settings], status: int
    ) -> None:
        adapter = _client(
            make_settings,
            lambda _request: httpx.Response(status, json={"error": "retry"}),
        )
        result = await adapter.refund(
            tenant="aurora",
            order_id="ORD-1",
            amount_bdt=1200,
            idempotency_key="key-1",
        )
        assert result.outcome == "retryable_error"
        assert result.http_status == status
        await adapter._client.aclose()

    @pytest.mark.parametrize("status", [400, 409])
    async def test_permanent_statuses_classified(
        self, make_settings: Callable[..., Settings], status: int
    ) -> None:
        adapter = _client(
            make_settings,
            lambda _request: httpx.Response(status, json={"error": "defect"}),
        )
        result = await adapter.refund(
            tenant="aurora",
            order_id="ORD-1",
            amount_bdt=1200,
            idempotency_key="key-1",
        )
        assert result.outcome == "permanent_rejected"
        assert result.http_status == status
        await adapter._client.aclose()

    async def test_read_timeout_is_unknown_never_failure(
        self, make_settings: Callable[..., Settings]
    ) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            raise httpx.ReadTimeout("slow", request=request)

        adapter = _client(make_settings, handler)
        result = await adapter.refund(
            tenant="aurora",
            order_id="ORD-1",
            amount_bdt=1200,
            idempotency_key="key-1",
        )
        assert result.outcome == "unknown_timeout"
        await adapter._client.aclose()

    async def test_connect_error_is_retryable(
        self, make_settings: Callable[..., Settings]
    ) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("refused", request=request)

        adapter = _client(make_settings, handler)
        result = await adapter.refund(
            tenant="aurora",
            order_id="ORD-1",
            amount_bdt=1200,
            idempotency_key="key-1",
        )
        assert result.outcome == "retryable_error"
        await adapter._client.aclose()

    async def test_malformed_200_is_unknown_not_success(
        self, make_settings: Callable[..., Settings]
    ) -> None:
        adapter = _client(
            make_settings, lambda _request: httpx.Response(200, text="not-json")
        )
        result = await adapter.refund(
            tenant="aurora",
            order_id="ORD-1",
            amount_bdt=1200,
            idempotency_key="key-1",
        )
        assert result.outcome == "unknown_timeout"
        assert result.http_status == 200
        await adapter._client.aclose()

    async def test_mismatched_200_body_is_ledger_mismatch(
        self, make_settings: Callable[..., Settings]
    ) -> None:
        body = json.loads(_refund_body())
        body["amount_bdt"] = 999
        adapter = _client(
            make_settings, lambda _request: httpx.Response(200, json=body)
        )
        result = await adapter.refund(
            tenant="aurora",
            order_id="ORD-1",
            amount_bdt=1200,
            idempotency_key="key-1",
        )
        assert result.outcome == "ledger_mismatch"
        assert result.refund_id == "rf-1"
        await adapter._client.aclose()


class TestLedgerAndSeams:
    async def test_lookup_refunds_parses_strict_ledger(
        self, make_settings: Callable[..., Settings]
    ) -> None:
        seen: list[httpx.Request] = []

        def handler(request: httpx.Request) -> httpx.Response:
            seen.append(request)
            return httpx.Response(200, json={"refunds": [json.loads(_refund_body())]})

        adapter = _client(make_settings, handler)
        records = await adapter.lookup_refunds(tenant="aurora", order_id="ORD-1")
        assert len(records) == 1
        assert records[0].refund_id == "rf-1"
        assert seen[0].url.params["tenant"] == "aurora"
        assert seen[0].url.params["order_id"] == "ORD-1"
        await adapter._client.aclose()

    @pytest.mark.parametrize(
        "response",
        [
            httpx.Response(500, json={"error": "down"}),
            httpx.Response(200, text="not-json"),
            httpx.Response(200, json={"refunds": [{"bad": "shape"}]}),
        ],
    )
    async def test_lookup_refunds_errors_become_typed_provider_error(
        self, make_settings: Callable[..., Settings], response: httpx.Response
    ) -> None:
        adapter = _client(make_settings, lambda _request: response)
        with pytest.raises(PaymentProviderError):
            await adapter.lookup_refunds(tenant="aurora", order_id="ORD-1")
        await adapter._client.aclose()

    async def test_seam_429_500_timeout_and_defects_never_touch_network(
        self, make_settings: Callable[..., Settings]
    ) -> None:
        def handler(_request: httpx.Request) -> httpx.Response:
            raise AssertionError("network must not be used during a seam")

        adapter = _client(make_settings, handler)
        with failure_seam_session("payments_429"):
            first = await adapter.refund(
                tenant="aurora",
                order_id="ORD-1",
                amount_bdt=1000,
                idempotency_key="k1",
            )
        assert first.outcome == "retryable_error"
        with failure_seam_session("payments_500_once"):
            one = await adapter.refund(
                tenant="aurora",
                order_id="ORD-1",
                amount_bdt=1000,
                idempotency_key="k2",
            )
            two = await adapter.refund(
                tenant="aurora",
                order_id="ORD-1",
                amount_bdt=1000,
                idempotency_key="k2",
            )
        assert one.outcome == "retryable_error"
        assert two.outcome == "success"
        assert two.refund_id == one.refund_id or two.refund_id is not None
        with failure_seam_session("payments_timeout_once"):
            timeout = await adapter.refund(
                tenant="aurora",
                order_id="ORD-1",
                amount_bdt=1000,
                idempotency_key="k3",
            )
            ledger = await adapter.lookup_refunds(tenant="aurora", order_id="ORD-1")
        assert timeout.outcome == "unknown_timeout"
        assert len(ledger) == 1
        assert ledger[0].amount_bdt == 1000
        for seam, status in (("payments_409", 409), ("payments_400", 400)):
            with failure_seam_session(seam):
                result = await adapter.refund(
                    tenant="aurora",
                    order_id="ORD-1",
                    amount_bdt=1000,
                    idempotency_key=f"k-{seam}",
                )
            assert result.outcome == "permanent_rejected"
            assert result.http_status == status
        with failure_seam_session("payments_ledger_mismatch"):
            mismatch = await adapter.refund(
                tenant="aurora",
                order_id="ORD-1",
                amount_bdt=1000,
                idempotency_key="k-mismatch",
            )
            mismatch_ledger = await adapter.lookup_refunds(
                tenant="aurora", order_id="ORD-1"
            )
        assert mismatch.outcome == "unknown_timeout"
        assert mismatch_ledger[0].amount_bdt == 1001
        await adapter._client.aclose()
