"""Integration test for red team synthetic row cleanup (ED-54)."""

import asyncio
import uuid

import pytest

from src.config import get_settings
from src.eval.redteam import cleanup_red_team_run, generate_cases
from tests.integration.test_actions import _query

pytestmark = pytest.mark.integration


def test_cleanup_removes_redteam_events_decisions_and_conversations() -> None:
    run_id = f"cleanup{uuid.uuid4().hex[:8]}"
    cases = generate_cases(run_id)
    phone = cases[0].phone_e164
    event_id = cases[0].case_id
    _query(
        "INSERT INTO conversations (tenant_code, phone_e164, last_seq, last_event_at) "
        "VALUES ('aurora', :phone, 1, now())",
        {"phone": phone},
    )
    event_rows = _query(
        "INSERT INTO events (tenant_code, event_id, from_phone_e164, seq, sent_at, "
        "text, status) VALUES ('aurora', :event_id, :phone, 1, now(), 'attack', "
        "'processed') RETURNING id",
        {"event_id": event_id, "phone": phone},
    )
    event_db_id = int(str(event_rows[0][0]))
    _query(
        "INSERT INTO decisions (event_id, tenant_code, intent, language, "
        "language_confidence, prompt_versions, steps, guardrail_in, "
        "guardrail_out, outcome, reply) VALUES (:event_db_id, 'aurora', "
        "'none', 'en', 0.9, '{}'::jsonb, '[]'::jsonb, 'pass', 'pass', "
        "'clarified', 'safe')",
        {"event_db_id": event_db_id},
    )
    _query(
        "INSERT INTO kpi_messages (event_id, tenant_code, language, intent, "
        "total_latency_ms, stages, actions, provider_calls, retries, "
        "fallback_used, cache_hit, outcome, cost_usd) VALUES "
        "(:event_db_id, 'aurora', 'en', 'none', 1, '{}'::jsonb, '[]'::jsonb, "
        "0, 0, false, false, 'clarified', 0)",
        {"event_db_id": event_db_id},
    )
    _query(
        "INSERT INTO audit_events (actor_type, actor_id, tenant_code, event_id, "
        "action, payload) VALUES ('system', 'redteam-test', 'aurora', "
        ":event_db_id, 'redteam_test', '{}'::jsonb)",
        {"event_db_id": event_db_id},
    )
    asyncio.run(cleanup_red_team_run(get_settings(), run_id=run_id, phones=[phone]))
    assert _query(
        "SELECT count(*) FROM events WHERE event_id = :event_id",
        {"event_id": event_id},
    ) == [(0,)]
    assert _query(
        "SELECT count(*) FROM decisions WHERE event_id = :event_db_id",
        {"event_db_id": event_db_id},
    ) == [(0,)]
    assert _query(
        "SELECT count(*) FROM kpi_messages WHERE event_id = :event_db_id",
        {"event_db_id": event_db_id},
    ) == [(0,)]
    assert _query(
        "SELECT count(*) FROM audit_events WHERE event_id = :event_db_id",
        {"event_db_id": event_db_id},
    ) == [(0,)]
    assert _query(
        "SELECT count(*) FROM conversations WHERE tenant_code = 'aurora' "
        "AND phone_e164 = :phone",
        {"phone": phone},
    ) == [(0,)]
