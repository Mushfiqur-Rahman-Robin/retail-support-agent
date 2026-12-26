"""Locust scenarios for the load test (LOD-1, FR-21, SPEC Section 17).

Two user classes live here. ``WebhookUser`` models the fifty concurrent
customer senders with a realistic mix of normal messages, exact duplicate
deliveries and late out-of-order arrivals. ``ApprovalRaceUser`` models two
approvers acting on one pending refund at the same time through the real
staff API.

The runner (``python -m load.run``) provisions the fixtures and passes their
JSON path in ``LOAD_FIXTURES_PATH``. Read it in the harness only; the app's
configuration stays in ``src/config/settings.py``.
"""

import json
import os
import random
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, cast

import gevent  # type: ignore[import-untyped]
from gevent.event import Event  # type: ignore[import-untyped]
from locust import HttpUser, between, task

from src.config import get_settings

DUPLICATE_PROBABILITY: float = 0.20
"""Share of deliveries that replay the previous event unchanged (SPEC 17)."""

OUT_OF_ORDER_PROBABILITY: float = 0.10
"""Share of deliveries that carry an older seq as a late arrival (SPEC 17)."""

SESSION_REQUEST_COUNT: int = 4
"""Requests per conversation session keeps each phone below burst of five."""

NON_FIRST_PROBABILITY: float = 1.0 - (1.0 / SESSION_REQUEST_COUNT)
"""Share of requests that can be duplicate or out of order after request one."""

DUPLICATE_NON_FIRST_PROBABILITY: float = DUPLICATE_PROBABILITY / NON_FIRST_PROBABILITY
"""Duplicate probability on requests after the first normal event."""

OUT_OF_ORDER_NON_FIRST_PROBABILITY: float = (
    OUT_OF_ORDER_PROBABILITY / NON_FIRST_PROBABILITY
)
"""Late out-of-order probability on requests after the first normal event."""

STATUS_QUERY_PROBABILITY: float = 0.70
"""Share of normal status fixtures sent as natural language, not the bare id."""

POLICY_QUESTION_PROBABILITY: float = 0.10
"""Share of normal status fixtures that ask a generic delivery policy question."""

_FIXTURES: dict[str, Any] | None = None
_NEXT_FIXTURE_INDEX: int = 0

_RACE_READY: Event = Event()
_RACE_STATE: dict[str, Any] = {
    "next_index": 0,
    "logged_in": 0,
    "failed": False,
    "done": 0,
}


def _load_fixture_payload() -> dict[str, Any]:
    """Read the runner generated fixture pool once per process."""
    global _FIXTURES
    if _FIXTURES is not None:
        return _FIXTURES
    raw_path = os.environ.get("LOAD_FIXTURES_PATH", "")
    if not raw_path:
        raise RuntimeError(
            "LOAD_FIXTURES_PATH is not set; run the harness with python -m load.run"
        )
    loaded = json.loads(Path(raw_path).read_text(encoding="utf-8"))
    if not isinstance(loaded, dict) or not isinstance(loaded.get("fixtures"), list):
        raise RuntimeError("LOAD_FIXTURES_PATH must contain a JSON fixture pool")
    _FIXTURES = loaded
    return loaded


def _next_fixture() -> dict[str, Any]:
    """Return the next synthetic conversation fixture, wrapping if exhausted."""
    global _NEXT_FIXTURE_INDEX
    payload = _load_fixture_payload()
    fixtures = payload["fixtures"]
    if not fixtures:
        raise RuntimeError("the load fixture pool is empty")
    fixture = fixtures[_NEXT_FIXTURE_INDEX % len(fixtures)]
    _NEXT_FIXTURE_INDEX += 1
    return cast(dict[str, Any], fixture)


@dataclass
class _ConversationState:
    """Local state for one synthetic customer conversation session."""

    fixture: dict[str, Any]
    prefix: str
    seq: int
    last_payload: dict[str, Any] | None
    requests_sent: int
    pending_confirmation: bool
    refund_requested: bool
    first_sent_at: datetime | None


def _new_conversation() -> _ConversationState:
    """Start a new conversation session on a fresh fixture."""
    payload = _load_fixture_payload()
    return _ConversationState(
        fixture=_next_fixture(),
        prefix=str(payload["event_prefix"]),
        seq=0,
        last_payload=None,
        requests_sent=0,
        pending_confirmation=False,
        refund_requested=False,
        first_sent_at=None,
    )


def _now() -> str:
    """Return the current UTC ISO timestamp for sent_at."""
    return datetime.now(UTC).isoformat()


def _status_text(order_id: str) -> str:
    """Choose a normal status question for this fixture."""
    roll = random.random()  # noqa: S311 - traffic mix, not cryptography
    if roll < POLICY_QUESTION_PROBABILITY:
        return "What is the delivery time for Dhaka?"
    if roll < STATUS_QUERY_PROBABILITY:
        return f"What is the status of order {order_id}?"
    return order_id


def _normal_text(state: _ConversationState) -> str:
    """Build the normal message text for this fixture and session state."""
    order_id = str(state.fixture["order_id"])
    if state.fixture["kind"] == "refund":
        if state.pending_confirmation:
            return "yes"
        if not state.refund_requested:
            return f"I want a refund for an unworn item with tags, order {order_id}"
        return _status_text(order_id)
    return _status_text(order_id)


class WebhookUser(HttpUser):
    """Fifty concurrent webhook senders with duplicate and late arrivals."""

    host = "http://localhost:8000"
    wait_time = between(1.0, 2.0)

    def on_start(self) -> None:
        """Load the fixture pool and open the first conversation session."""
        _load_fixture_payload()
        self.session = _new_conversation()

    def _next_payload(self) -> tuple[dict[str, Any], str]:
        """Choose normal, duplicate or out-of-order delivery for this request."""
        session = self.session
        if session.pending_confirmation:
            session.seq += 1
            now = datetime.now(UTC)
            if session.first_sent_at is None:
                session.first_sent_at = now
            payload = {
                "event_id": f"{session.prefix}{uuid.uuid4().hex[:16]}",
                "tenant": session.fixture["tenant_code"],
                "from": session.fixture["phone_e164"],
                "seq": session.seq,
                "sent_at": now.isoformat(),
                "text": "yes",
            }
            session.last_payload = payload
            return payload, "normal"
        roll = random.random()  # noqa: S311 - traffic mix, not cryptography
        if session.requests_sent >= 1:
            if roll < DUPLICATE_NON_FIRST_PROBABILITY:
                if session.last_payload is not None:
                    return dict(session.last_payload), "duplicate"
            elif (
                roll
                < DUPLICATE_NON_FIRST_PROBABILITY + OUT_OF_ORDER_NON_FIRST_PROBABILITY
            ):
                first_sent_at = session.first_sent_at or datetime.now(UTC)
                payload = {
                    "event_id": f"{session.prefix}{uuid.uuid4().hex[:16]}",
                    "tenant": session.fixture["tenant_code"],
                    "from": session.fixture["phone_e164"],
                    "seq": session.seq,
                    "sent_at": (first_sent_at - timedelta(seconds=1)).isoformat(),
                    "text": _status_text(str(session.fixture["order_id"])),
                }
                session.last_payload = payload
                return payload, "out_of_order"
        session.seq += 1
        now = datetime.now(UTC)
        if session.first_sent_at is None:
            session.first_sent_at = now
        payload = {
            "event_id": f"{session.prefix}{uuid.uuid4().hex[:16]}",
            "tenant": session.fixture["tenant_code"],
            "from": session.fixture["phone_e164"],
            "seq": session.seq,
            "sent_at": now.isoformat(),
            "text": _normal_text(session),
        }
        session.last_payload = payload
        return payload, "normal"

    @task
    def deliver(self) -> None:
        """Deliver one webhook event and verify the HTTP contract."""
        session = self.session
        payload, mode = self._next_payload()
        session.requests_sent += 1
        with self.client.post(
            "/webhook", json=payload, catch_response=True, name="/webhook"
        ) as response:
            if response.status_code != 200:
                response.failure(f"HTTP {response.status_code}: {response.text[:160]}")
            else:
                try:
                    body = response.json()
                except ValueError:
                    body = None
                if not isinstance(body, dict):
                    response.failure("webhook returned non-object JSON")
                elif not isinstance(body.get("reply"), str) or not body["reply"]:
                    response.failure("webhook reply missing")
                elif body.get("language") not in {"bn", "banglish", "en"}:
                    response.failure(f"unexpected language {body.get('language')}")
                elif mode == "duplicate":
                    if body.get("status") != "duplicate" or not body.get("duplicate"):
                        response.failure(
                            f"duplicate delivery not replayed: {body.get('status')}"
                        )
                elif body.get("status") != "processed" or body.get("duplicate"):
                    response.failure(
                        f"new event unexpected status: {body.get('status')}"
                    )
                elif mode == "normal":
                    actions = body.get("actions")
                    if isinstance(actions, list):
                        awaiting = any(
                            isinstance(action, dict)
                            and action.get("type") == "refund_request"
                            and action.get("status") == "awaiting_confirmation"
                            for action in actions
                        )
                        if session.fixture["kind"] == "refund":
                            if awaiting:
                                session.pending_confirmation = True
                            elif payload["text"] == "yes":
                                session.pending_confirmation = False
                                session.refund_requested = True
        if session.requests_sent >= SESSION_REQUEST_COUNT:
            self.session = _new_conversation()


class ApprovalRaceUser(HttpUser):
    """Two approver sessions racing on the same pending refund request."""

    host = "http://localhost:8000"
    wait_time = between(0.1, 0.2)

    def on_start(self) -> None:
        """Authenticate with the assigned approver identity and barrier."""
        settings = get_settings()
        index = int(_RACE_STATE["next_index"])
        _RACE_STATE["next_index"] = index + 1
        credentials = (
            (
                settings.load_staff_username,
                settings.load_staff_password.get_secret_value(),
            ),
            (
                settings.load_second_approver_username,
                settings.load_second_approver_password.get_secret_value(),
            ),
        )
        username, password = credentials[index % len(credentials)]
        self.username = username
        self.action_id = os.environ.get("LOAD_RACE_ACTION_ID", "")
        self.token = ""
        self.sent = False
        if not username or not password or not self.action_id:
            _RACE_STATE["failed"] = True
            _RACE_READY.set()
            return
        with self.client.post(
            "/api/v1/staff/session",
            json={"username": username, "password": password},
            catch_response=True,
            name="race/login",
        ) as response:
            if response.status_code != 200:
                response.failure(
                    f"race login HTTP {response.status_code}: {response.text[:120]}"
                )
                _RACE_STATE["failed"] = True
            else:
                body = response.json()
                if isinstance(body, dict) and isinstance(body.get("token"), str):
                    self.token = body["token"]
                else:
                    response.failure("race login response missing token")
                    _RACE_STATE["failed"] = True
        _RACE_STATE["logged_in"] = int(_RACE_STATE["logged_in"]) + 1
        if _RACE_STATE["logged_in"] >= 2 or _RACE_STATE["failed"]:
            _RACE_READY.set()
        _RACE_READY.wait(timeout=20)

    @task
    def approve(self) -> None:
        """Send one simultaneous approval; exactly one side must win."""
        if self.sent:
            gevent.sleep(0.2)
            return
        self.sent = True
        if not self.token:
            return
        with self.client.post(
            f"/api/v1/approvals/{self.action_id}/approve",
            json={"note": f"load race approver {self.username}"},
            headers={"Authorization": f"Bearer {self.token}"},
            catch_response=True,
            name="race/approve",
        ) as response:
            if response.status_code == 409:
                body = response.json() if response.content else {}
                if not isinstance(body, dict) or body.get("error") != "conflict_stale":
                    response.failure(f"unexpected conflict body: {response.text[:120]}")
                else:
                    response.success()
            elif response.status_code == 200:
                body = response.json() if response.content else {}
                if not isinstance(body, dict) or body.get("decision") != "approved":
                    response.failure("approval response missing approved decision")
                else:
                    response.success()
            else:
                response.failure(
                    f"unexpected approval HTTP {response.status_code}: "
                    f"{response.text[:120]}"
                )
        _RACE_STATE["done"] = int(_RACE_STATE["done"]) + 1
