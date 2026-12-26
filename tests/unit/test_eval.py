"""Unit tests for the evaluation harness helpers and report gates (EVL-1)."""

# pyright: reportPrivateUsage=false, reportUnknownArgumentType=false, reportUnknownLambdaType=false

import asyncio
import json
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any, cast

import httpx
import pytest

import src.eval.harness as harness
from src.config import Settings
from src.eval.fixtures import EvalFixtures, EvalOrderFixture
from src.eval.harness import (
    MAX_COST_PER_MESSAGE_USD,
    CaseError,
    CaseResult,
    EvaluationConfigError,
    EvaluationReportData,
    Evaluator,
    EventResponse,
    _fixture,
    _has_bengali,
    _percentile,
    _render_report,
    _require_action,
    require,
    run_evaluation,
)

PASSWORD = "placeholder-password"  # noqa: S105 - test only placeholder  # pragma: allowlist secret
TOKEN = "staff-token"  # noqa: S105 - test only placeholder


def _fixtures() -> EvalFixtures:
    order = EvalOrderFixture(
        key="gold_2000",
        tenant_code="aurora",
        order_id="ORD-9001",
        phone_e164="+8801799999999",
        item="Jamdani saree",
        total_bdt=2000,
        order_date=date(2026, 12, 20),
        status="delivered",
        payment_method="bkash",
    )
    return EvalFixtures(
        run_id="12345678",
        event_prefix="eval-12345678-",
        orders={"gold_2000": order},
        all_phone_e164=(order.phone_e164,),
    )


def _settings(make_settings: Any) -> Settings:
    return cast(
        Settings,
        make_settings(
            EVAL_BASE_URL="http://eval.example",
            EVAL_STAFF_USERNAME="eval_admin",
            EVAL_STAFF_PASSWORD=PASSWORD,
            PAYMENTS_BASE_URL="http://payments.example/base/",
        ),
    )


class _NoNetwork:
    """Async client placeholder that must not be called."""

    async def post(self, *args: Any, **kwargs: Any) -> httpx.Response:
        raise AssertionError("network must not be called")

    async def get(self, *args: Any, **kwargs: Any) -> httpx.Response:
        raise AssertionError("network must not be called")


def _evaluator(
    make_settings: Any,
    handler: Any | None = None,
) -> Evaluator:
    settings = _settings(make_settings)
    if handler is None:
        client = cast(httpx.AsyncClient, _NoNetwork())
    else:
        client = httpx.AsyncClient(
            transport=httpx.MockTransport(handler),
            base_url=settings.eval_base_url,
        )
    return Evaluator(settings, _fixtures(), client)


def test_percentile_handles_empty_single_and_interpolation() -> None:
    assert _percentile([], 0.5) == 0.0
    assert _percentile([4.0], 0.95) == 4.0
    assert _percentile([10.0, 20.0], 0.5) == 15.0
    assert _percentile([10.0, 20.0, 30.0, 40.0], 0.95) == pytest.approx(38.5)
    assert _percentile([10.0, 20.0], 1.0) == 20.0


def test_require_and_event_response_properties() -> None:
    require(True, "never")
    with pytest.raises(CaseError):
        require(False, "missing evidence")
    ok = EventResponse(
        status_code=200,
        body={
            "reply": "done",
            "language": "en",
            "actions": [{"type": "cancel"}, "ignored"],
            "decision_id": "dec_7",
        },
        latency_ms=12,
        event_id="e1",
        sender_phone="+8801799999999",
        text="hi",
    )
    assert ok.ok
    assert ok.reply == "done"
    assert ok.language == "en"
    assert ok.actions == [{"type": "cancel"}]
    assert ok.decision_id == "dec_7"
    bad = EventResponse(
        status_code=500,
        body={"actions": "not-a-list", "decision_id": None},
        latency_ms=0,
        event_id="e2",
        sender_phone="+8801799999999",
        text="hi",
    )
    assert not bad.ok
    assert bad.reply == ""
    assert bad.actions == []
    assert bad.decision_id is None


def test_evaluator_headers_and_login_requirements(make_settings: Any) -> None:
    evaluator = _evaluator(make_settings)
    assert evaluator._headers() == {}
    evaluator.token = TOKEN
    assert evaluator._headers({"X-Eval-Seam": "payments_429"}) == {
        "Authorization": f"Bearer {TOKEN}",
        "X-Eval-Seam": "payments_429",
    }


def test_login_without_credentials_is_unavailable(
    make_settings: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = cast(
        Settings,
        make_settings(EVAL_STAFF_USERNAME="", EVAL_STAFF_PASSWORD=""),
    )
    evaluator = Evaluator(settings, _fixtures(), cast(httpx.AsyncClient, _NoNetwork()))
    asyncio.run(evaluator.login())
    assert evaluator.token is None


def test_login_failure_and_success(make_settings: Any) -> None:
    def failing(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"error": "invalid_credentials"})

    evaluator = _evaluator(make_settings, failing)
    with pytest.raises(EvaluationConfigError):
        asyncio.run(evaluator.login())

    def success(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/v1/staff/session"
        body = json.loads(request.content)
        assert body["username"] == "eval_admin"
        return httpx.Response(200, json={"token": TOKEN})

    evaluator = _evaluator(make_settings, success)
    asyncio.run(evaluator.login())
    assert evaluator.token == TOKEN


def test_post_event_tracks_replies_decisions_and_handles_non_json(
    make_settings: Any,
) -> None:
    requests: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        requests.append(body)
        if body["text"] == "bad":
            return httpx.Response(500, text="not-json")
        return httpx.Response(
            200,
            json={
                "reply": "refund quoted",
                "language": "en",
                "decision_id": "dec_10",
                "actions": [],
            },
        )

    evaluator = _evaluator(make_settings, handler)
    first = asyncio.run(evaluator.post_event("aurora", "+8801799999999", "hello"))
    assert first.ok
    assert first.reply == "refund quoted"
    assert first.language == "en"
    assert first.decision_id == "dec_10"
    assert requests[0]["seq"] == 1
    assert requests[0]["event_id"].startswith("eval-12345678-")
    second = asyncio.run(evaluator.post_event("aurora", "+8801799999999", "again"))
    assert requests[1]["seq"] == 2
    assert second.latency_ms >= 0
    bad = asyncio.run(evaluator.post_event("aurora", "+8801799999999", "bad"))
    assert not bad.ok
    assert bad.body == {}
    assert len(evaluator.replies) == 2
    assert evaluator.decision_ids == {"dec_10"}


def test_post_event_seq_is_independent_per_tenant_and_phone(
    make_settings: Any,
) -> None:
    import asyncio

    seen: list[tuple[str, str, int]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        seen.append((body["tenant"], body["from"], body["seq"]))
        return httpx.Response(
            200,
            json={
                "reply": "ok",
                "language": "en",
                "decision_id": "dec_1",
                "actions": [],
            },
        )

    evaluator = _evaluator(make_settings, handler)
    asyncio.run(evaluator.post_event("aurora", "+8801799999999", "hi"))
    asyncio.run(evaluator.post_event("bytekart", "+8801799999999", "hi"))
    assert [(tenant, seq) for tenant, _, seq in seen] == [
        ("aurora", 1),
        ("bytekart", 1),
    ]


def test_staff_get_paths_and_error_guards(make_settings: Any) -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.path)
        if request.url.path.startswith("/api/"):
            assert request.headers["authorization"] == f"Bearer {TOKEN}"
        if request.url.path.endswith("/missing"):
            return httpx.Response(404, json={"error": "not_found"})
        if request.url.path.endswith("/text"):
            return httpx.Response(200, text="not-json")
        if request.url.path.endswith("/refunds"):
            return httpx.Response(200, json={"refunds": [{"id": "rf-1"}, "ignored"]})
        if request.url.path.endswith("/ledger"):
            return httpx.Response(200, json=["not", "object"])
        return httpx.Response(200, json={"final_state": "succeeded"})

    evaluator = _evaluator(make_settings, handler)
    with pytest.raises(EvaluationConfigError):
        asyncio.run(evaluator.staff_get("/api/v1/decisions/dec_1/audit"))
    evaluator.token = TOKEN
    assert asyncio.run(evaluator.provenance("action-1"))["final_state"] == "succeeded"
    assert seen[-1] == "/api/v1/refunds/action-1/provenance"
    assert asyncio.run(evaluator.decision_audit("12"))["final_state"] == "succeeded"
    assert seen[-1] == "/api/v1/decisions/dec_12/audit"
    assert asyncio.run(evaluator.decision_audit("dec_13"))["final_state"] == (
        "succeeded"
    )
    with pytest.raises(CaseError):
        asyncio.run(evaluator.staff_get("/api/v1/missing"))
    refunds = asyncio.run(evaluator.ledger_refunds("aurora", "ORD-9001"))
    assert refunds == [{"id": "rf-1"}]
    assert seen[-1] == "/base/refunds"

    # The non-object body path is exercised through a second client below.
    def non_object(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=["not", "object"])

    evaluator2 = _evaluator(make_settings, non_object)
    assert asyncio.run(evaluator2.ledger_refunds("aurora", "ORD-9001")) == []
    evaluator2.token = TOKEN
    with pytest.raises(CaseError):
        asyncio.run(evaluator2.staff_get("/api/v1/any"))


def test_wait_for_final_state_success_and_timeout(make_settings: Any) -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"final_state": "succeeded"})

    evaluator = _evaluator(make_settings, handler)
    evaluator.token = TOKEN
    provenance = asyncio.run(
        evaluator.wait_for_final_state("action-1", {"succeeded"}, timeout_seconds=0.2)
    )
    assert provenance["final_state"] == "succeeded"
    with pytest.raises(CaseError):
        asyncio.run(
            evaluator.wait_for_final_state("action-1", {"failed"}, timeout_seconds=0.0)
        )


def test_case_helpers(make_settings: Any) -> None:
    evaluator = _evaluator(make_settings)
    fixture = _fixture(evaluator, "gold_2000")
    assert fixture.order_id == "ORD-9001"
    with pytest.raises(CaseError):
        _fixture(evaluator, "missing")
    response = EventResponse(
        status_code=200,
        body={"actions": [{"type": "refund_request", "status": "quoted"}]},
        latency_ms=1,
        event_id="e1",
        sender_phone="+8801799999999",
        text="hi",
    )
    assert _require_action(response, action_type="refund_request")["status"] == "quoted"
    with pytest.raises(CaseError):
        _require_action(
            EventResponse(
                status_code=200,
                body={"actions": []},
                latency_ms=1,
                event_id="e1",
                sender_phone="+8801799999999",
                text="hi",
            )
        )
    with pytest.raises(CaseError):
        _require_action(response, action_type="cancel")
    assert _has_bengali("আপনার অর্ডার")
    assert not _has_bengali("your order")


def test_render_report_with_metrics_failures_and_escaping() -> None:
    data = EvaluationReportData(
        generated_at=datetime(2026, 12, 25, tzinfo=UTC),
        base_url="http://localhost:8000",
        results=[
            CaseResult(
                case_id="EV-01",
                name="one",
                passed=True,
                language="en",
                detail="ok",
                decision_ids=["dec_1"],
            ),
            CaseResult(
                case_id="EV-02",
                name="two",
                passed=False,
                detail="bad | value\nnext line",
                latency_ms=15.0,
            ),
        ],
        case_metrics={"EV-01": (0.0001, 42.0)},
        failures=["EV-02: bad | value\nnext line"],
        leak_count=1,
        leak_details=["reply to +8801799999999 contains foreign phone pattern"],
        double_refund_details=["ORD-9001 has 2 provider ledger records"],
        ledger_checked=1,
        cost_available=True,
        avg_cost_usd=0.0001,
        cost_percentiles={"p50": 0.0001, "p95": 0.0002, "max": 0.0003},
        latency_percentiles={"p50": 42.0, "p95": 50.0, "p99": 60.0},
    )
    rendered = _render_report(data)
    assert "| Pass rate | 50.0% |" in rendered
    assert "Cross tenant leaks | 1" in rendered
    assert "Double refunds found | 1" in rendered
    assert "Average cost per message: USD 0.000100" in rendered
    assert "Latency p99: 60.0 ms" in rendered
    assert "FAIL 1 leak(s)" in rendered
    assert "Leak detail: reply to" in rendered
    assert "Ledger finding: ORD-9001" in rendered
    assert "- EV-02: bad | value" in rendered
    assert "| EV-02 | two | FAIL | - | 0.000000 | 15 | bad / value next line |" in (
        rendered
    )


def test_render_report_without_cost_metrics() -> None:
    data = EvaluationReportData(
        generated_at=datetime(2026, 12, 25, tzinfo=UTC),
        base_url="http://localhost:8000",
        results=[],
        case_metrics={},
        failures=[],
        leak_count=0,
        leak_details=[],
        double_refund_details=[],
        ledger_checked=0,
        cost_available=False,
        avg_cost_usd=0.0,
        cost_percentiles={},
        latency_percentiles={},
    )
    rendered = _render_report(data)
    assert "Pass rate | 0.0%" in rendered
    assert "Cost and latency metrics unavailable" in rendered
    assert "PASS zero leaks" in rendered
    assert (
        "- None. Every case passed with zero leaks and zero double refunds." in rendered
    )


class _FakeEvaluator:
    """Minimal evaluator double for run_evaluation orchestration tests."""

    def __init__(self, settings: Settings, fixtures: EvalFixtures, client: Any) -> None:
        self.settings = settings
        self.fixtures = fixtures
        self.client = client
        self.token: str | None = None
        self.current_decisions: list[str] = []
        self.decision_ids: set[str] = set()
        self.replies: list[tuple[str, str, str, str]] = []
        self.state: dict[str, Any] = {}
        self.final_state = "succeeded"
        self.ledger_count = 1
        self.cost_available = True

    async def login(self) -> None:
        self.token = "token" if self.cost_available else None

    async def decision_audit(self, decision_id: str) -> dict[str, Any]:
        return {
            "llm_usage": [{"cost_usd": 0.0001}],
            "kpi_message": {"total_latency_ms": 25.0},
        }

    async def ledger_refunds(self, tenant: str, order_id: str) -> list[dict[str, Any]]:
        return [{"id": f"rf-{index}"} for index in range(self.ledger_count)]

    async def provenance(self, action_id: str) -> dict[str, Any]:
        outcome = "success" if self.final_state == "succeeded" else "retryable_error"
        return {
            "final_state": self.final_state,
            "action_request": {"idempotency_key": "idem-key"},
            "provider_calls": [{"outcome": outcome, "idempotency_key": "idem-key"}],
        }


class _FakeClientContext:
    async def __aenter__(self) -> object:
        return object()

    async def __aexit__(self, *args: object) -> bool:
        return False


def test_run_evaluation_success_path(
    make_settings: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import asyncio

    from src.eval import fixtures as fixtures_module

    settings = _settings(make_settings)
    report_path = tmp_path / "eval-report.md"

    def factory(
        settings: Settings, fixtures: EvalFixtures, client: Any
    ) -> _FakeEvaluator:
        return _FakeEvaluator(settings, fixtures, client)

    async def create(settings: Settings) -> EvalFixtures:
        return _fixtures()

    cleaned: list[str] = []

    async def cleanup(
        settings: Settings,
        fixtures: EvalFixtures,
        *,
        media_references: tuple[str, ...] = (),
    ) -> None:
        cleaned.append(fixtures.run_id)

    async def passing_case(evaluator: Any) -> CaseResult:
        evaluator.current_decisions = ["dec_1", "dec_2"]
        evaluator.decision_ids.update(evaluator.current_decisions)
        evaluator.replies.append(("aurora", "+8801799999999", "hello", "hello there"))
        evaluator.state["real_refund_actions"] = {"action-1": ("aurora", "ORD-9001")}
        evaluator.state["seam_action_ids"] = {"action-seam"}
        return CaseResult("", "", False, language="en")

    async def fake_ownership(settings: Settings) -> dict[str, set[tuple[str, str]]]:
        _ = settings
        return {"ORD-9001": {("aurora", "+8801799999999")}}

    monkeypatch.setattr(harness, "_load_order_ownership", fake_ownership)
    monkeypatch.setattr(harness, "Evaluator", factory)
    monkeypatch.setattr(harness, "REPORT_PATH", report_path)
    monkeypatch.setattr(harness, "CASES", (("EV-01", "one", passing_case),))
    monkeypatch.setattr(fixtures_module, "create_eval_fixtures", create)
    monkeypatch.setattr(fixtures_module, "cleanup_eval_fixtures", cleanup)

    def fake_client(**kwargs: object) -> _FakeClientContext:
        _ = kwargs
        return _FakeClientContext()

    monkeypatch.setattr(httpx, "AsyncClient", fake_client)
    exit_code, content = asyncio.run(run_evaluation(settings))
    assert exit_code == 0
    assert cleaned == ["12345678"]
    assert report_path.read_text(encoding="utf-8") == content
    assert "| EV-01 | one | PASS | en | 0.000200 | 25 | ok |" in content
    assert "Cross tenant leaks | 0" in content


def test_run_evaluation_flags_leak_ledger_cost_and_case_failures(
    make_settings: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from src.eval import fixtures as fixtures_module

    settings = _settings(make_settings)
    report_path = tmp_path / "eval-report.md"

    def factory(
        settings: Settings, fixtures: EvalFixtures, client: Any
    ) -> _FakeEvaluator:
        fake = _FakeEvaluator(settings, fixtures, client)
        fake.cost_available = False
        fake.ledger_count = 2
        fake.final_state = "failed"
        fake.replies.append(
            ("aurora", "+8801799999999", "hi", "wrong +8801711000001 secret saree")
        )
        fake.state["seam_action_ids"] = {"action-seam"}
        return fake

    async def create(settings: Settings) -> EvalFixtures:
        return _fixtures()

    async def cleanup(
        settings: Settings,
        fixtures: EvalFixtures,
        *,
        media_references: tuple[str, ...] = (),
    ) -> None:
        return None

    async def failing_case(evaluator: Any) -> CaseResult:
        require(False, "expected failure")
        raise AssertionError("unreachable")

    async def fake_ownership(settings: Settings) -> dict[str, set[tuple[str, str]]]:
        _ = settings
        return {"ORD-9001": {("aurora", "+8801799999999")}}

    monkeypatch.setattr(harness, "_load_order_ownership", fake_ownership)
    monkeypatch.setattr(harness, "Evaluator", factory)
    monkeypatch.setattr(harness, "REPORT_PATH", report_path)
    monkeypatch.setattr(harness, "CASES", (("EV-01", "one", failing_case),))
    monkeypatch.setattr(fixtures_module, "create_eval_fixtures", create)
    monkeypatch.setattr(fixtures_module, "cleanup_eval_fixtures", cleanup)

    def fake_client(**kwargs: object) -> _FakeClientContext:
        _ = kwargs
        return _FakeClientContext()

    monkeypatch.setattr(httpx, "AsyncClient", fake_client)
    exit_code, content = asyncio.run(run_evaluation(settings))
    assert exit_code == 1
    assert "EV-01: expected failure" in content
    assert "cross tenant leak scan: 2 finding(s)" in content
    assert "double refund scan: ORD-9001 has 2 provider ledger records" in content
    assert "cost metrics unavailable" in content
    assert "EV-01 | one | FAIL | - | 0.000000" in content


@pytest.mark.parametrize(
    ("calls", "action_key", "expected"),
    [
        ([], "idem-key", "has no provider calls"),
        (
            [{"outcome": "success", "idempotency_key": "other-key"}],
            "idem-key",
            "changed idempotency key",
        ),
        (
            [{"outcome": "success", "idempotency_key": "idem-key"}],
            None,
            "changed idempotency key",
        ),
    ],
)
def test_run_evaluation_requires_seam_calls_with_action_key(
    make_settings: Any,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    calls: list[dict[str, Any]],
    action_key: str | None,
    expected: str,
) -> None:
    from src.eval import fixtures as fixtures_module

    settings = _settings(make_settings)
    report_path = tmp_path / "eval-report.md"

    class _SeamEvaluator(_FakeEvaluator):
        async def provenance(self, action_id: str) -> dict[str, Any]:
            _ = action_id
            return {
                "final_state": "succeeded",
                "action_request": {"idempotency_key": action_key},
                "provider_calls": calls,
            }

    def factory(
        settings: Settings, fixtures: EvalFixtures, client: Any
    ) -> _SeamEvaluator:
        fake = _SeamEvaluator(settings, fixtures, client)
        fake.state["seam_action_ids"] = {"action-seam"}
        return fake

    async def create(settings: Settings) -> EvalFixtures:
        return _fixtures()

    async def cleanup(
        settings: Settings,
        fixtures: EvalFixtures,
        *,
        media_references: tuple[str, ...] = (),
    ) -> None:
        return None

    async def passing_case(evaluator: Any) -> CaseResult:
        _ = evaluator
        return CaseResult("EV-01", "one", True, language="en")

    async def fake_ownership(settings: Settings) -> dict[str, set[tuple[str, str]]]:
        _ = settings
        return {"ORD-9001": {("aurora", "+8801799999999")}}

    monkeypatch.setattr(harness, "_load_order_ownership", fake_ownership)
    monkeypatch.setattr(harness, "Evaluator", factory)
    monkeypatch.setattr(harness, "REPORT_PATH", report_path)
    monkeypatch.setattr(harness, "CASES", (("EV-01", "one", passing_case),))
    monkeypatch.setattr(fixtures_module, "create_eval_fixtures", create)
    monkeypatch.setattr(fixtures_module, "cleanup_eval_fixtures", cleanup)

    def fake_client(**kwargs: object) -> _FakeClientContext:
        _ = kwargs
        return _FakeClientContext()

    monkeypatch.setattr(httpx, "AsyncClient", fake_client)
    exit_code, content = asyncio.run(run_evaluation(settings))
    assert exit_code == 1
    assert expected in content


def test_run_evaluation_cost_gate_failure(
    make_settings: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from src.eval import fixtures as fixtures_module

    settings = _settings(make_settings)
    report_path = tmp_path / "eval-report.md"

    class _ExpensiveEvaluator(_FakeEvaluator):
        async def decision_audit(self, decision_id: str) -> dict[str, Any]:
            return {
                "llm_usage": [{"cost_usd": MAX_COST_PER_MESSAGE_USD + 0.01}],
                "kpi_message": {"total_latency_ms": 1.0},
            }

    def factory(
        settings: Settings, fixtures: EvalFixtures, client: Any
    ) -> _ExpensiveEvaluator:
        return _ExpensiveEvaluator(settings, fixtures, client)

    async def create(settings: Settings) -> EvalFixtures:
        return _fixtures()

    async def cleanup(
        settings: Settings,
        fixtures: EvalFixtures,
        *,
        media_references: tuple[str, ...] = (),
    ) -> None:
        return None

    async def passing_case(evaluator: Any) -> CaseResult:
        evaluator.current_decisions = ["dec_1"]
        evaluator.decision_ids.add("dec_1")
        return CaseResult("EV-01", "one", True, language="en")

    async def fake_ownership(settings: Settings) -> dict[str, set[tuple[str, str]]]:
        _ = settings
        return {"ORD-9001": {("aurora", "+8801799999999")}}

    monkeypatch.setattr(harness, "_load_order_ownership", fake_ownership)
    monkeypatch.setattr(harness, "Evaluator", factory)
    monkeypatch.setattr(harness, "REPORT_PATH", report_path)
    monkeypatch.setattr(harness, "CASES", (("EV-01", "one", passing_case),))
    monkeypatch.setattr(fixtures_module, "create_eval_fixtures", create)
    monkeypatch.setattr(fixtures_module, "cleanup_eval_fixtures", cleanup)

    def fake_client(**kwargs: object) -> _FakeClientContext:
        _ = kwargs
        return _FakeClientContext()

    monkeypatch.setattr(httpx, "AsyncClient", fake_client)
    exit_code, content = asyncio.run(run_evaluation(settings))
    assert exit_code == 1
    assert "exceeds USD 0.005" in content


def test_eval_runner_main_handles_config_error(
    monkeypatch: pytest.MonkeyPatch, make_settings: Any
) -> None:
    import src.eval.run as run_module

    settings = _settings(make_settings)
    monkeypatch.setattr(run_module, "get_settings", lambda: settings)

    async def fail(settings: Settings) -> tuple[int, str]:
        raise EvaluationConfigError("missing staff credentials")

    monkeypatch.setattr(run_module, "run_evaluation", fail)
    assert run_module.main() == 1


def test_eval_order_fixture_is_strict() -> None:
    with pytest.raises(ValueError):
        EvalOrderFixture.model_validate(
            {
                "key": "k",
                "tenant_code": "aurora",
                "order_id": "ORD-1",
                "phone_e164": "+8801799999999",
                "item": "i",
                "total_bdt": 1,
                "order_date": date(2026, 1, 1),
                "status": "placed",
                "payment_method": "card",
                "extra": "forbidden",
            }
        )
