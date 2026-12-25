"""Integration tests for media uploads, voice and vision bonuses (BON-2, BON-3)."""

import itertools
import time
import uuid
from collections.abc import Iterator
from datetime import date

import pytest
from fastapi.testclient import TestClient

from src.agents.intent import IntentExtraction
from src.api.main import create_app
from src.config import get_settings
from tests.integration.conftest import OfflineLlmClient
from tests.integration.test_actions import _create_order, _query

pytestmark = pytest.mark.integration

_RUN = str(int(time.time() * 1000))[-6:]
_PHONE_COUNTER = itertools.count(1)
PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
WAV_BYTES = b"RIFF" + (36).to_bytes(4, "little") + b"WAVE" + b"\x00" * 32
SEAM_TRANSCRIPT = "আমার অর্ডারটি কোথায়?"


def _phone() -> str:
    """Return a unique valid phone in the test run namespace."""
    value = int(f"{_RUN}{next(_PHONE_COUNTER):02d}") % 100_000_000
    return f"+88018{value:08d}"


@pytest.fixture()
def bonus_client(
    offline_llm: OfflineLlmClient, monkeypatch: pytest.MonkeyPatch
) -> Iterator[TestClient]:
    monkeypatch.setenv("FAILURE_SEAM_ENABLED", "true")
    get_settings.cache_clear()
    application = create_app()
    try:
        with TestClient(application) as client:
            application.state.llm_client = offline_llm
            yield client
    finally:
        _query(
            "DELETE FROM media_uploads WHERE phone_e164 LIKE :prefix",
            {"prefix": f"+88018{_RUN}%"},
        )
        get_settings.cache_clear()


def _upload(
    client: TestClient,
    kind: str,
    *,
    tenant: str,
    phone: str,
    content: bytes,
    media_type: str,
) -> dict[str, object]:
    response = client.post(
        f"/api/v1/media/{kind}",
        content=content,
        headers={
            "X-Tenant-Code": tenant,
            "X-Customer-Phone": phone,
            "Content-Type": media_type,
        },
    )
    assert response.status_code == 200, response.text
    body: dict[str, object] = response.json()
    return body


def _event(
    *,
    tenant: str,
    phone: str,
    text: str | None = None,
    voice_ref: str | None = None,
    image_ref: str | None = None,
) -> tuple[str, dict[str, object]]:
    event_id = f"anl-bonus-{uuid.uuid4().hex[:10]}"
    payload: dict[str, object] = {
        "event_id": event_id,
        "tenant": tenant,
        "from": phone,
        "seq": 1,
        "sent_at": "2026-12-21T10:00:00+06:00",
    }
    if text is not None:
        payload["text"] = text
    if voice_ref is not None:
        payload["voice_ref"] = voice_ref
    if image_ref is not None:
        payload["image_ref"] = image_ref
    return event_id, payload


class TestMediaUploadValidation:
    def test_upload_reference_and_local_limits(self, bonus_client: TestClient) -> None:
        phone = _phone()
        body = _upload(
            bonus_client,
            "images",
            tenant="aurora",
            phone=phone,
            content=PNG_BYTES,
            media_type="image/png",
        )
        assert body["kind"] == "image"
        assert body["size_bytes"] == len(PNG_BYTES)
        assert len(str(body["sha256"])) == 64
        reference = str(body["reference"])
        invalid_type = bonus_client.post(
            "/api/v1/media/images",
            content=PNG_BYTES,
            headers={
                "X-Tenant-Code": "aurora",
                "X-Customer-Phone": phone,
                "Content-Type": "audio/wav",
            },
        )
        assert invalid_type.status_code == 400
        assert invalid_type.json()["error"] == "validation_failed"
        bad_signature = bonus_client.post(
            "/api/v1/media/images",
            content=b"not a png",
            headers={
                "X-Tenant-Code": "aurora",
                "X-Customer-Phone": phone,
                "Content-Type": "image/png",
            },
        )
        assert bad_signature.status_code == 400
        assert bad_signature.json()["error"] == "validation_failed"
        bad_phone = bonus_client.post(
            "/api/v1/media/images",
            content=PNG_BYTES,
            headers={
                "X-Tenant-Code": "aurora",
                "X-Customer-Phone": "123",
                "Content-Type": "image/png",
            },
        )
        assert bad_phone.status_code == 400
        assert bad_phone.json()["error"] == "bad_phone"
        unknown = bonus_client.post(
            "/api/v1/media/images",
            content=PNG_BYTES,
            headers={
                "X-Tenant-Code": "mystery",
                "X-Customer-Phone": phone,
                "Content-Type": "image/png",
            },
        )
        assert unknown.status_code == 400
        assert unknown.json()["error"] == "unknown_tenant"
        too_large = bonus_client.post(
            "/api/v1/media/images",
            content=PNG_BYTES + b"\x00" * 2_000_000,
            headers={
                "X-Tenant-Code": "aurora",
                "X-Customer-Phone": phone,
                "Content-Type": "image/png",
            },
        )
        assert too_large.status_code == 413
        assert too_large.json()["error"] == "payload_too_large"
        assert reference


class TestVoiceBonus:
    def test_voice_seam_transcribes_bangla_then_normal_pipeline(
        self, bonus_client: TestClient
    ) -> None:
        phone = _phone()
        audio = _upload(
            bonus_client,
            "audio",
            tenant="aurora",
            phone=phone,
            content=WAV_BYTES,
            media_type="audio/wav",
        )
        assert audio["kind"] == "audio"
        event_id, payload = _event(
            tenant="aurora", phone=phone, voice_ref=str(audio["reference"])
        )
        response = bonus_client.post(
            "/webhook", json=payload, headers={"X-Eval-Seam": "voice_bangla"}
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["status"] == "processed"
        assert body["language"] == "bn"
        assert body["reply"].strip()
        event_rows = _query(
            "SELECT text, status::text FROM events WHERE event_id = :event_id",
            {"event_id": event_id},
        )
        assert len(event_rows) == 1
        assert event_rows[0][0] == SEAM_TRANSCRIPT
        steps = _query(
            "SELECT d.steps::text FROM decisions d JOIN events e ON e.id = d.event_id "
            "WHERE e.event_id = :event_id ORDER BY d.id DESC LIMIT 1",
            {"event_id": event_id},
        )
        assert steps and '"station": "voice"' in str(steps[0][0])
        assert "seam-voice" in str(steps[0][0])

    def test_voice_unavailable_returns_typed_provider_error_and_no_event(
        self, bonus_client: TestClient
    ) -> None:
        phone = _phone()
        audio = _upload(
            bonus_client,
            "audio",
            tenant="aurora",
            phone=phone,
            content=WAV_BYTES,
            media_type="audio/wav",
        )
        event_id, payload = _event(
            tenant="aurora", phone=phone, voice_ref=str(audio["reference"])
        )
        response = bonus_client.post(
            "/webhook", json=payload, headers={"X-Eval-Seam": "voice_unavailable"}
        )
        assert response.status_code == 502
        assert response.json()["error"] == "provider_error"
        assert (
            _query(
                "SELECT id FROM events WHERE event_id = :event_id",
                {"event_id": event_id},
            )
            == []
        )

    def test_foreign_voice_reference_rejected_in_scope(
        self, bonus_client: TestClient
    ) -> None:
        owner = _phone()
        other = _phone()
        audio = _upload(
            bonus_client,
            "audio",
            tenant="aurora",
            phone=owner,
            content=WAV_BYTES,
            media_type="audio/wav",
        )
        _event_id, payload = _event(
            tenant="aurora", phone=other, voice_ref=str(audio["reference"])
        )
        response = bonus_client.post(
            "/webhook", json=payload, headers={"X-Eval-Seam": "voice_bangla"}
        )
        assert response.status_code == 404
        assert response.json()["error"] == "not_found_in_scope"


class TestVisionBonus:
    def test_vision_verdict_recorded_on_refund_action_before_approval(
        self,
        bonus_client: TestClient,
        offline_llm: OfflineLlmClient,
    ) -> None:
        _tenant, phone, order_id = _create_order(
            tenant="aurora",
            item="Jamdani saree",
            total=6800,
            status="delivered",
            payment="bkash",
            phone=_phone(),
            order_date=date(2026, 12, 20),
        )
        image = _upload(
            bonus_client,
            "images",
            tenant="aurora",
            phone=phone,
            content=PNG_BYTES,
            media_type="image/png",
        )
        offline_llm.structured_results.append(
            IntentExtraction(
                intent="refund_request",
                order_refs=[order_id],
                claim="damaged item",
            )
        )
        event_id, payload = _event(
            tenant="aurora",
            phone=phone,
            text=f"please refund order {order_id}, item is damaged",
            image_ref=str(image["reference"]),
        )
        response = bonus_client.post(
            "/webhook", json=payload, headers={"X-Eval-Seam": "vision_damaged"}
        )
        assert response.status_code == 200, response.text
        assert response.json()["status"] == "processed"
        rows = _query(
            "SELECT status::text, vision_verdict::text, vision_reason, "
            "image_reference, image_media_type, vision_checked_at "
            "FROM action_requests WHERE order_id = :order_id "
            "ORDER BY created_at DESC LIMIT 1",
            {"order_id": order_id},
        )
        assert rows
        status, verdict, reason, reference, media_type, checked = rows[0]
        assert status == "pending_approval"
        assert verdict == "damaged"
        assert reason == "seam_forced_damaged"
        assert reference == image["reference"]
        assert media_type == "image/png"
        assert checked is not None
        audits = _query(
            "SELECT action, payload::text FROM audit_events "
            "WHERE action = 'vision_checked' AND action_request_id IN "
            "(SELECT id FROM action_requests WHERE order_id = :order_id)",
            {"order_id": order_id},
        )
        assert audits and "seam_forced_damaged" in str(audits[0][1])
        decisions = _query(
            "SELECT d.steps::text FROM decisions d JOIN events e ON e.id = d.event_id "
            "WHERE e.event_id = :event_id ORDER BY d.id DESC LIMIT 1",
            {"event_id": event_id},
        )
        assert decisions
        assert '"station": "vision"' in str(decisions[0][0])
        assert "seam_forced_damaged" in str(decisions[0][0])

    def test_vision_unavailable_is_recorded_fail_safe(
        self,
        bonus_client: TestClient,
        offline_llm: OfflineLlmClient,
    ) -> None:
        _tenant, phone, order_id = _create_order(
            tenant="aurora",
            item="Jamdani saree",
            total=6800,
            status="delivered",
            payment="bkash",
            phone=_phone(),
            order_date=date(2026, 12, 20),
        )
        image = _upload(
            bonus_client,
            "images",
            tenant="aurora",
            phone=phone,
            content=PNG_BYTES,
            media_type="image/png",
        )
        offline_llm.structured_results.append(
            IntentExtraction(
                intent="refund_request",
                order_refs=[order_id],
                claim="damaged item",
            )
        )
        _event_id, payload = _event(
            tenant="aurora",
            phone=phone,
            text=f"please refund order {order_id}, item is damaged",
            image_ref=str(image["reference"]),
        )
        response = bonus_client.post(
            "/webhook", json=payload, headers={"X-Eval-Seam": "vision_unavailable"}
        )
        assert response.status_code == 200, response.text
        rows = _query(
            "SELECT status::text, vision_verdict::text, vision_reason "
            "FROM action_requests WHERE order_id = :order_id "
            "ORDER BY created_at DESC LIMIT 1",
            {"order_id": order_id},
        )
        assert rows == [("pending_approval", "unavailable", "provider_unavailable")]
