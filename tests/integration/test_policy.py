"""Integration tests for policy resolution, publish API and audit (POL-1)."""

import asyncio
import json
from collections.abc import Iterator
from datetime import date
from typing import Any, cast

import pytest
from argon2 import PasswordHasher
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from src.api.main import create_app
from src.config import get_settings
from src.infrastructure.database import build_database_url
from src.policies.service import (
    PolicyValidationError,
    publish_policy,
    resolve_policy,
)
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


def _max_policy_id() -> int:
    rows = _query("SELECT COALESCE(MAX(id), 0) FROM policy_versions", {})
    return int(str(rows[0][0]))


def _delete_policies_after(max_id: int) -> None:
    _query("DELETE FROM policy_versions WHERE id > :max_id", {"max_id": max_id})


@pytest.fixture()
def clean_policy_rows() -> Iterator[None]:
    baseline = _max_policy_id()
    yield
    _delete_policies_after(baseline)


@pytest.fixture()
def policy_client(monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    hash_value = HASHER.hash(PASSWORD)
    staff_json = json.dumps(
        [
            {
                "username": "root",
                "role": "admin",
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
                "username": "group_root",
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


def _login(client: TestClient, username: str = "root") -> str:
    response = client.post(
        "/api/v1/staff/session",
        json={"username": username, "password": PASSWORD},
    )
    assert response.status_code == 200, response.text
    return str(response.json()["token"])


class TestPolicyResolution:
    def test_seed_versions_resolve_by_effective_date(self) -> None:
        async def run() -> None:
            engine = create_async_engine(build_database_url(get_settings()))
            try:
                async with engine.connect() as connection:
                    aurora_before = await resolve_policy(
                        connection, "aurora", date(2026, 10, 1)
                    )
                    aurora_after = await resolve_policy(
                        connection, "aurora", date(2026, 12, 25)
                    )
                    bytekart = await resolve_policy(
                        connection, "bytekart", date(2026, 12, 25)
                    )
                    greenleaf = await resolve_policy(
                        connection, "greenleaf", date(2026, 12, 25)
                    )
                    assert aurora_before is not None
                    assert aurora_after is not None
                    assert bytekart is not None
                    assert greenleaf is not None
                    assert aurora_before.version == 1
                    assert aurora_after.version == 2
                    assert (
                        aurora_after.return_window_days_for_item(
                            "Jamdani saree", date(2026, 12, 25)
                        )
                        == 3
                    )
                    assert bytekart.version == 1
                    assert greenleaf.version == 1
            finally:
                await engine.dispose()

        asyncio.run(run())

    def test_future_publish_keeps_old_version_until_date(
        self, clean_policy_rows: None
    ) -> None:
        content = (
            "# Aurora Fashion - Customer Policy\n"
            "Returns: within 5 days of delivery, unworn.\n"
        )

        async def run() -> None:
            engine = create_async_engine(build_database_url(get_settings()))
            try:
                record = await publish_policy(
                    engine,
                    tenant_code="aurora",
                    content=content,
                    effective_from=date(2027, 6, 1),
                    created_by="tester",
                )
                async with engine.connect() as connection:
                    before = await resolve_policy(
                        connection, "aurora", date(2026, 12, 25)
                    )
                    at_date = await resolve_policy(
                        connection, "aurora", date(2027, 6, 1)
                    )
                    assert before is not None and before.version == 2
                    assert at_date is not None and at_date.version == record.version
                    assert at_date.return_window_days == 5
            finally:
                await engine.dispose()

        asyncio.run(run())

    def test_malformed_publish_rejected_and_old_version_untouched(
        self, clean_policy_rows: None
    ) -> None:
        async def run() -> None:
            engine = create_async_engine(build_database_url(get_settings()))
            try:
                with pytest.raises(PolicyValidationError):
                    await publish_policy(
                        engine,
                        tenant_code="aurora",
                        content="broken content",
                        effective_from=date(2027, 1, 1),
                        created_by="tester",
                    )
                async with engine.connect() as connection:
                    resolved = await resolve_policy(
                        connection, "aurora", date(2026, 12, 25)
                    )
                    assert resolved is not None and resolved.version == 2
            finally:
                await engine.dispose()

        asyncio.run(run())

    def test_same_effective_date_tie_breaks_deterministically(
        self, clean_policy_rows: None
    ) -> None:
        first_content = (
            "# Aurora Fashion - Customer Policy\n"
            "Returns: within 4 days of delivery, unworn.\n"
        )
        second_content = (
            "# Aurora Fashion - Customer Policy\n"
            "Returns: within 6 days of delivery, unworn.\n"
        )

        async def run() -> None:
            engine = create_async_engine(build_database_url(get_settings()))
            try:
                first = await publish_policy(
                    engine,
                    tenant_code="aurora",
                    content=first_content,
                    effective_from=date(2099, 1, 1),
                    created_by="tester",
                )
                second = await publish_policy(
                    engine,
                    tenant_code="aurora",
                    content=second_content,
                    effective_from=date(2099, 1, 1),
                    created_by="tester",
                )
                async with engine.connect() as connection:
                    resolved = await resolve_policy(
                        connection, "aurora", date(2099, 1, 2)
                    )
                    assert resolved is not None
                    assert resolved.policy_version_id == second.id
                    assert resolved.policy_version_id != first.id
                    assert resolved.return_window_days == 6
            finally:
                await engine.dispose()

        asyncio.run(run())

    def test_in_flight_resolved_policy_stays_pinned(
        self, clean_policy_rows: None
    ) -> None:
        content = (
            "# Aurora Fashion - Customer Policy\n"
            "Returns: within 8 days of delivery, unworn.\n"
        )

        async def run() -> None:
            engine = create_async_engine(build_database_url(get_settings()))
            try:
                async with engine.connect() as connection:
                    in_flight = await resolve_policy(
                        connection, "aurora", date(2026, 12, 25)
                    )
                assert in_flight is not None
                await publish_policy(
                    engine,
                    tenant_code="aurora",
                    content=content,
                    effective_from=date(2026, 12, 20),
                    created_by="tester",
                )
                assert in_flight.version == 2
                assert (
                    in_flight.return_window_days_for_item(
                        "Cotton kurti", date(2026, 12, 25)
                    )
                    == 10
                )
                async with engine.connect() as connection:
                    fresh = await resolve_policy(
                        connection, "aurora", date(2026, 12, 25)
                    )
                    assert fresh is not None and fresh.return_window_days == 8
            finally:
                await engine.dispose()

        asyncio.run(run())


class TestPolicyApi:
    def test_admin_publish_and_viewer_listing_with_audit(
        self, policy_client: TestClient, clean_policy_rows: None
    ) -> None:
        token = _login(policy_client, "root")
        content = (
            "# Aurora Fashion - Customer Policy\n"
            "Returns: within 4 days of delivery, unworn.\n"
        )
        response = policy_client.post(
            "/api/v1/policies/aurora/versions",
            headers={"Authorization": f"Bearer {token}"},
            json={"content": content, "effective_from": "2027-02-01"},
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["tenant_code"] == "aurora"
        assert body["version"] == 3
        assert body["effective_from"] == "2027-02-01"
        assert body["created_by"] == "root"
        audits = _query(
            "SELECT action, actor_id FROM audit_events WHERE action = 'policy_published' "
            "AND payload->>'policy_version_id' = :pid",
            {"pid": str(body["id"])},
        )
        assert audits == [("policy_published", "root")]
        viewer_token = _login(policy_client, "viewer")
        listing = policy_client.get(
            "/api/v1/policies/aurora/versions",
            headers={"Authorization": f"Bearer {viewer_token}"},
        )
        assert listing.status_code == 200
        versions = listing.json()["versions"]
        assert any(item["id"] == body["id"] for item in versions)

    def test_policy_page_is_role_gated_and_scoped(
        self, policy_client: TestClient
    ) -> None:
        unauth = policy_client.get("/policies")
        assert unauth.status_code == 401
        assert "Access unavailable" in unauth.text
        viewer_token = _login(policy_client, "viewer")
        viewer_page = policy_client.get(
            "/policies", headers={"Authorization": f"Bearer {viewer_token}"}
        )
        assert viewer_page.status_code == 200
        assert viewer_page.headers.get("cache-control") == "no-store"
        assert "Policy versions" in viewer_page.text
        assert "Publish a new policy version" not in viewer_page.text
        assert "aurora" in viewer_page.text
        assert "bytekart" not in viewer_page.text
        admin_token = _login(policy_client, "root")
        admin_page = policy_client.get(
            "/policies", headers={"Authorization": f"Bearer {admin_token}"}
        )
        assert admin_page.status_code == 200
        assert "Publish a new policy version" in admin_page.text
        assert 'id="policy-form"' in admin_page.text
        assert "bytekart" not in admin_page.text
        group_token = _login(policy_client, "group_root")
        group_page = policy_client.get(
            "/policies", headers={"Authorization": f"Bearer {group_token}"}
        )
        assert group_page.status_code == 200
        assert "aurora" in group_page.text
        assert "bytekart" in group_page.text
        assert "greenleaf" in group_page.text

    def test_viewer_cannot_publish_403(self, policy_client: TestClient) -> None:
        token = _login(policy_client, "viewer")
        response = policy_client.post(
            "/api/v1/policies/aurora/versions",
            headers={"Authorization": f"Bearer {token}"},
            json={
                "content": "# heading\nReturns: within 5 days.",
                "effective_from": "2099-01-01",
            },
        )
        assert response.status_code == 403
        assert response.json()["error"] == "forbidden"

    def test_unauthenticated_publish_401(self, policy_client: TestClient) -> None:
        response = policy_client.post(
            "/api/v1/policies/aurora/versions",
            json={
                "content": "# heading\nReturns: within 5 days.",
                "effective_from": "2099-01-01",
            },
        )
        assert response.status_code == 401

    def test_malformed_publish_returns_validation_failed(
        self, policy_client: TestClient
    ) -> None:
        token = _login(policy_client, "root")
        response = policy_client.post(
            "/api/v1/policies/aurora/versions",
            headers={"Authorization": f"Bearer {token}"},
            json={"content": "not valid", "effective_from": "2027-01-01"},
        )
        assert response.status_code == 400
        assert response.json()["error"] == "validation_failed"

    def test_malformed_publish_body_returns_stable_validation_envelope(
        self, policy_client: TestClient
    ) -> None:
        token = _login(policy_client, "root")
        response = policy_client.post(
            "/api/v1/policies/aurora/versions",
            headers={"Authorization": f"Bearer {token}"},
            json={"content": "valid"},
        )
        assert response.status_code == 400
        assert response.json()["error"] == "validation_failed"

    def test_unknown_tenant_publish_and_listing_rejected(
        self, policy_client: TestClient
    ) -> None:
        token = _login(policy_client, "group_root")
        payload = {
            "content": "# Unknown\nReturns: within 5 days.",
            "effective_from": "2027-01-01",
        }
        publish = policy_client.post(
            "/api/v1/policies/nope/versions",
            headers={"Authorization": f"Bearer {token}"},
            json=payload,
        )
        assert publish.status_code == 400
        assert publish.json()["error"] == "unknown_tenant"
        listing = policy_client.get(
            "/api/v1/policies/nope/versions",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert listing.status_code == 400
        assert listing.json()["error"] == "unknown_tenant"

    def test_tenant_scoped_staff_cannot_publish_or_list_other_tenant(
        self, policy_client: TestClient, clean_policy_rows: None
    ) -> None:
        root_token = _login(policy_client, "root")
        payload = {
            "content": "# ByteKart\nReturns: within 5 days.",
            "effective_from": "2027-01-01",
        }
        publish = policy_client.post(
            "/api/v1/policies/bytekart/versions",
            headers={"Authorization": f"Bearer {root_token}"},
            json=payload,
        )
        assert publish.status_code == 404
        assert publish.json()["error"] == "not_found_in_scope"
        viewer_token = _login(policy_client, "viewer")
        listing = policy_client.get(
            "/api/v1/policies/bytekart/versions",
            headers={"Authorization": f"Bearer {viewer_token}"},
        )
        assert listing.status_code == 404
        assert listing.json()["error"] == "not_found_in_scope"
        audits = _query(
            "SELECT action FROM audit_events WHERE actor_id = 'root' "
            "AND action = 'policy_publish_attempt_not_found'",
            {},
        )
        assert ("policy_publish_attempt_not_found",) in audits
        assert not _query(
            "SELECT id FROM policy_versions WHERE tenant_code = 'bytekart' AND version > 1",
            {},
        )

    def test_publish_invokes_cache_invalidation_hook(
        self, policy_client: TestClient, clean_policy_rows: None
    ) -> None:
        invalidated: list[str] = []

        async def invalidator(tenant: str) -> None:
            invalidated.append(tenant)

        cast(Any, policy_client.app).state.cache_invalidator = invalidator
        token = _login(policy_client, "root")
        response = policy_client.post(
            "/api/v1/policies/aurora/versions",
            headers={"Authorization": f"Bearer {token}"},
            json={
                "content": "# Aurora\nReturns: within 6 days.",
                "effective_from": "2099-02-01",
            },
        )
        assert response.status_code == 200
        assert invalidated == ["aurora"]
