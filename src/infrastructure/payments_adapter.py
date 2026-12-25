"""Payment provider HTTP adapter over plain httpx (FR-12, SPEC 12.2, ED-21).

The bundled mock is unreliable by design: 429 and 500 are retryable with the
same idempotency key, a slow completion surfaces as a timeout unknown
outcome that must be reconciled through the ledger or the same key, and 409
or 400 are permanent defect signals. Timeouts are always configured, no
vendor SDK is imported, and provider outcome classification is typed.
"""

import time
from typing import Literal

import httpx
from pydantic import BaseModel, ConfigDict, Field

from src.config import Settings
from src.domain.errors import DomainError
from src.domain.failure_seam import (
    FailureSeam,
    current_failure_seam_state,
    is_payment_seam,
)
from src.observability import get_logger

logger = get_logger(__name__)

RETRYABLE_HTTP_STATUSES: frozenset[int] = frozenset({408, 429, 500, 502, 503, 504})
PERMANENT_HTTP_STATUSES: frozenset[int] = frozenset({400, 409})


class PaymentProviderError(DomainError):
    """The provider ledger lookup failed and must be retried later."""


class PaymentCallResult(BaseModel):
    """One typed provider outcome classification (SPEC Section 12.2)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    outcome: Literal[
        "retryable_error",
        "success",
        "unknown_timeout",
        "permanent_rejected",
        "ledger_mismatch",
    ]
    http_status: int | None = None
    refund_id: str | None = None
    latency_ms: int = Field(ge=0)


class RefundProviderResponse(BaseModel):
    """The mock provider refund response shape, strict at the boundary."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    tenant: str = Field(min_length=1)
    order_id: str = Field(min_length=1)
    amount_bdt: int = Field(ge=0)
    refund_id: str = Field(min_length=1)


class LedgerRefund(BaseModel):
    """One provider ledger record returned by GET /refunds."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    tenant: str = Field(min_length=1)
    order_id: str = Field(min_length=1)
    amount_bdt: int = Field(ge=0)
    refund_id: str = Field(min_length=1)


class RefundLedgerResponse(BaseModel):
    """The strict provider ledger response shape."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    refunds: list[LedgerRefund]


class PaymentsClient:
    """Plain HTTP adapter to the payment provider mock with seam support."""

    def __init__(
        self,
        settings: Settings,
        http_client: httpx.AsyncClient,
    ) -> None:
        """Wire typed configuration and the injected HTTP client."""
        self._settings = settings
        self._client = http_client
        self._base_url = settings.payments_base_url.rstrip("/")

    def _timeout(self) -> httpx.Timeout:
        """Build the strict connect and read timeout pair (SPEC 12)."""
        connect = float(self._settings.payments_timeout_connect_s)
        read = float(self._settings.payments_timeout_read_s)
        return httpx.Timeout(connect=connect, read=read, write=read, pool=connect)

    def _seam_refund(
        self,
        tenant: str,
        order_id: str,
        amount_bdt: int,
        idempotency_key: str,
    ) -> PaymentCallResult | None:
        """Return a deterministic seam result when a payment seam is active."""
        state = current_failure_seam_state()
        if state is None or not is_payment_seam(state.mode):
            return None
        attempt = state.next_attempt(idempotency_key)
        mode = state.mode
        if mode is FailureSeam.PAYMENTS_429:
            return PaymentCallResult(
                outcome="retryable_error", http_status=429, latency_ms=1
            )
        if mode is FailureSeam.PAYMENTS_409:
            return PaymentCallResult(
                outcome="permanent_rejected", http_status=409, latency_ms=1
            )
        if mode is FailureSeam.PAYMENTS_400:
            return PaymentCallResult(
                outcome="permanent_rejected", http_status=400, latency_ms=1
            )
        if mode is FailureSeam.PAYMENTS_500_ONCE:
            if attempt == 1:
                return PaymentCallResult(
                    outcome="retryable_error", http_status=500, latency_ms=1
                )
            record = state.record_refund(idempotency_key, tenant, order_id, amount_bdt)
            return PaymentCallResult(
                outcome="success",
                http_status=200,
                refund_id=record.refund_id,
                latency_ms=1,
            )
        if mode is FailureSeam.PAYMENTS_TIMEOUT_ONCE:
            record = state.record_refund(idempotency_key, tenant, order_id, amount_bdt)
            if attempt == 1:
                return PaymentCallResult(
                    outcome="unknown_timeout", http_status=None, latency_ms=1
                )
            return PaymentCallResult(
                outcome="success",
                http_status=200,
                refund_id=record.refund_id,
                latency_ms=1,
            )
        if mode is FailureSeam.PAYMENTS_LEDGER_MISMATCH:
            if attempt == 1:
                from src.domain.failure_seam import SeamLedgerRefund

                state.ledger[idempotency_key] = SeamLedgerRefund(
                    tenant=tenant,
                    order_id=order_id,
                    amount_bdt=amount_bdt + 1,
                    refund_id="mismatch-refund",
                )
                return PaymentCallResult(
                    outcome="unknown_timeout", http_status=None, latency_ms=1
                )
            return PaymentCallResult(
                outcome="ledger_mismatch", http_status=200, latency_ms=1
            )
        return None

    async def refund(
        self,
        *,
        tenant: str,
        order_id: str,
        amount_bdt: int,
        idempotency_key: str,
    ) -> PaymentCallResult:
        """Call POST /refund with the immutable key and classify the result."""
        seam_result = self._seam_refund(tenant, order_id, amount_bdt, idempotency_key)
        if seam_result is not None:
            return seam_result
        started = time.monotonic()
        try:
            response = await self._client.post(
                f"{self._base_url}/refund",
                json={
                    "tenant": tenant,
                    "order_id": order_id,
                    "amount_bdt": amount_bdt,
                },
                headers={"Idempotency-Key": idempotency_key},
                timeout=self._timeout(),
            )
        except httpx.TimeoutException:
            return PaymentCallResult(
                outcome="unknown_timeout",
                latency_ms=int((time.monotonic() - started) * 1000),
            )
        except httpx.HTTPError as error:
            logger.warning(
                "payments.transport_error",
                error_type=type(error).__name__,
                tenant=tenant,
                order_id=order_id,
            )
            return PaymentCallResult(
                outcome="retryable_error",
                latency_ms=int((time.monotonic() - started) * 1000),
            )
        latency_ms = int((time.monotonic() - started) * 1000)
        if response.status_code == 200:
            try:
                parsed = RefundProviderResponse.model_validate(response.json())
            except ValueError:
                return PaymentCallResult(
                    outcome="unknown_timeout",
                    http_status=200,
                    latency_ms=latency_ms,
                )
            if (
                parsed.tenant != tenant
                or parsed.order_id != order_id
                or parsed.amount_bdt != amount_bdt
            ):
                return PaymentCallResult(
                    outcome="ledger_mismatch",
                    http_status=200,
                    refund_id=parsed.refund_id,
                    latency_ms=latency_ms,
                )
            return PaymentCallResult(
                outcome="success",
                http_status=200,
                refund_id=parsed.refund_id,
                latency_ms=latency_ms,
            )
        if response.status_code in PERMANENT_HTTP_STATUSES:
            return PaymentCallResult(
                outcome="permanent_rejected",
                http_status=response.status_code,
                latency_ms=latency_ms,
            )
        return PaymentCallResult(
            outcome="retryable_error",
            http_status=response.status_code,
            latency_ms=latency_ms,
        )

    async def lookup_refunds(self, *, tenant: str, order_id: str) -> list[LedgerRefund]:
        """Query GET /refunds for reconciliation (EC-Y-11, EC-Y-22)."""
        state = current_failure_seam_state()
        if state is not None and is_payment_seam(state.mode):
            return [
                LedgerRefund(
                    tenant=record.tenant,
                    order_id=record.order_id,
                    amount_bdt=record.amount_bdt,
                    refund_id=record.refund_id,
                )
                for record in state.ledger.values()
                if record.tenant == tenant and record.order_id == order_id
            ]
        try:
            response = await self._client.get(
                f"{self._base_url}/refunds",
                params={"tenant": tenant, "order_id": order_id},
                timeout=self._timeout(),
            )
        except httpx.TimeoutException as error:
            raise PaymentProviderError("provider ledger lookup timed out") from error
        except httpx.HTTPError as error:
            raise PaymentProviderError("provider ledger lookup failed") from error
        if response.status_code != 200:
            raise PaymentProviderError(
                f"provider ledger returned HTTP {response.status_code}"
            )
        try:
            parsed = RefundLedgerResponse.model_validate(response.json())
        except ValueError as error:
            raise PaymentProviderError(
                "provider ledger response was malformed"
            ) from error
        return list(parsed.refunds)
