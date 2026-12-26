"""Integration tests for media uploads, voice and vision bonuses (BON-2, BON-3)."""

import itertools
import threading
import time
import uuid
from collections.abc import Iterator
from datetime import date, datetime
from typing import Any, cast

import pytest
from fastapi.testclient import TestClient

from src.agents.intent import IntentExtraction
from src.api.main import create_app
from src.config import get_settings
from src.domain.media import (
    AsrTranscript,
    MediaProviderError,
    VisionAssessment,
    VisionVerdict,
)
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
        _query(
            "DELETE FROM conversations WHERE tenant_code = 'aurora' "
            "AND phone_e164 LIKE :prefix",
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


class _CountingVision:
    """Vision double that records adapter invocations."""

    def __init__(self) -> None:
        self.calls = 0

    async def assess(self, **kwargs: object) -> object:
        _ = kwargs
        self.calls += 1
        raise MediaProviderError("not configured in test")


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
            "SELECT text, status::text, message_type::text, "
            "message_kinds::text[] FROM events WHERE event_id = :event_id",
            {"event_id": event_id},
        )
        assert len(event_rows) == 1
        assert event_rows[0][0] == SEAM_TRANSCRIPT
        assert event_rows[0][2] == "voice"
        assert cast(list[str], event_rows[0][3]) == ["voice"]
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

    def test_duplicate_voice_replays_without_rerunning_asr(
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
        first = bonus_client.post(
            "/webhook", json=payload, headers={"X-Eval-Seam": "voice_bangla"}
        )
        assert first.status_code == 200, first.text
        replay = bonus_client.post(
            "/webhook", json=payload, headers={"X-Eval-Seam": "voice_unavailable"}
        )
        assert replay.status_code == 200, replay.text
        assert replay.json()["duplicate"] is True
        assert replay.json()["decision_id"] == first.json()["decision_id"]
        decisions = _query(
            "SELECT count(*) FROM decisions d JOIN events e ON e.id = d.event_id "
            "WHERE e.event_id = :event_id",
            {"event_id": event_id},
        )
        assert decisions == [(1,)]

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


class TestMultimodalCombinations:
    def test_voice_plus_text_combines_transcript_and_typed_note(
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
            tenant="aurora",
            phone=phone,
            text="Please also check ORD-2001",
            voice_ref=str(audio["reference"]),
        )
        response = bonus_client.post(
            "/webhook", json=payload, headers={"X-Eval-Seam": "voice_bangla"}
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["status"] == "processed"
        rows = _query(
            "SELECT text, voice_reference, message_type::text, "
            "message_kinds::text[] FROM events WHERE event_id = :event_id",
            {"event_id": event_id},
        )
        assert len(rows) == 1
        stored_text = str(rows[0][0])
        assert SEAM_TRANSCRIPT in stored_text
        assert "Please also check ORD-2001" in stored_text
        assert rows[0][1] == audio["reference"]
        assert rows[0][2] == "mixed"
        assert cast(list[str], rows[0][3]) == ["text", "voice"]
        steps = _query(
            "SELECT d.steps::text FROM decisions d JOIN events e ON e.id = d.event_id "
            "WHERE e.event_id = :event_id ORDER BY d.id DESC LIMIT 1",
            {"event_id": event_id},
        )
        assert steps and '"station": "voice"' in str(steps[0][0])

        replay = bonus_client.post(
            "/webhook", json=payload, headers={"X-Eval-Seam": "voice_unavailable"}
        )
        assert replay.status_code == 200, replay.text
        assert replay.json()["duplicate"] is True

        collision_payload = dict(payload)
        collision_payload["text"] = "A different typed note"
        collision = bonus_client.post(
            "/webhook",
            json=collision_payload,
            headers={"X-Eval-Seam": "voice_bangla"},
        )
        assert collision.status_code == 400
        assert collision.json()["error"] == "duplicate_collision"

    def test_voice_plus_image_keeps_both_media_steps(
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
        image = _upload(
            bonus_client,
            "images",
            tenant="aurora",
            phone=phone,
            content=PNG_BYTES,
            media_type="image/png",
        )
        event_id, payload = _event(
            tenant="aurora",
            phone=phone,
            voice_ref=str(audio["reference"]),
            image_ref=str(image["reference"]),
        )
        response = bonus_client.post(
            "/webhook", json=payload, headers={"X-Eval-Seam": "voice_bangla"}
        )
        assert response.status_code == 200, response.text
        rows = _query(
            "SELECT voice_reference, image_reference, message_type::text, "
            "message_kinds::text[] FROM events WHERE event_id = :event_id",
            {"event_id": event_id},
        )
        assert rows == [
            (
                audio["reference"],
                image["reference"],
                "mixed",
                ["image", "voice"],
            )
        ]
        steps = _query(
            "SELECT d.steps::text FROM decisions d JOIN events e ON e.id = d.event_id "
            "WHERE e.event_id = :event_id ORDER BY d.id DESC LIMIT 1",
            {"event_id": event_id},
        )
        assert steps
        assert '"station": "voice"' in str(steps[0][0])
        assert '"station": "vision"' in str(steps[0][0])

    def test_voice_typed_text_and_image_can_arrive_together(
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
        image = _upload(
            bonus_client,
            "images",
            tenant="aurora",
            phone=phone,
            content=PNG_BYTES,
            media_type="image/png",
        )
        event_id, payload = _event(
            tenant="aurora",
            phone=phone,
            text="Please check ORD-2001",
            voice_ref=str(audio["reference"]),
            image_ref=str(image["reference"]),
        )
        response = bonus_client.post(
            "/webhook", json=payload, headers={"X-Eval-Seam": "voice_bangla"}
        )
        assert response.status_code == 200, response.text
        rows = _query(
            "SELECT text, voice_reference, image_reference, message_type::text, "
            "message_kinds::text[] FROM events WHERE event_id = :event_id",
            {"event_id": event_id},
        )
        assert len(rows) == 1
        assert SEAM_TRANSCRIPT in str(rows[0][0])
        assert "Please check ORD-2001" in str(rows[0][0])
        assert rows[0][1] == audio["reference"]
        assert rows[0][2] == image["reference"]
        assert rows[0][3] == "mixed"
        assert cast(list[str], rows[0][4]) == ["text", "image", "voice"]
        steps = _query(
            "SELECT d.steps::text FROM decisions d JOIN events e ON e.id = d.event_id "
            "WHERE e.event_id = :event_id ORDER BY d.id DESC LIMIT 1",
            {"event_id": event_id},
        )
        assert steps
        assert '"station": "voice"' in str(steps[0][0])
        assert '"station": "vision"' in str(steps[0][0])

    def test_image_only_is_accepted_and_asks_for_order_details(
        self, bonus_client: TestClient
    ) -> None:
        phone = _phone()
        image = _upload(
            bonus_client,
            "images",
            tenant="aurora",
            phone=phone,
            content=PNG_BYTES,
            media_type="image/png",
        )
        event_id, payload = _event(
            tenant="aurora",
            phone=phone,
            image_ref=str(image["reference"]),
        )
        response = bonus_client.post(
            "/webhook", json=payload, headers={"X-Eval-Seam": "vision_damaged"}
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["status"] == "processed"
        assert body["language"] == "en"
        assert "photo" in str(body["reply"]).lower()
        assert "order number" in str(body["reply"]).lower()
        rows = _query(
            "SELECT text, image_reference, message_type::text, "
            "message_kinds::text[] FROM events WHERE event_id = :event_id",
            {"event_id": event_id},
        )
        assert rows == [("", image["reference"], "image", ["image"])]
        steps = _query(
            "SELECT d.steps::text FROM decisions d JOIN events e ON e.id = d.event_id "
            "WHERE e.event_id = :event_id ORDER BY d.id DESC LIMIT 1",
            {"event_id": event_id},
        )
        assert steps and '"station": "vision"' in str(steps[0][0])


class TestMediaCaps:
    def test_combined_media_total_cap_rejects_before_provider_calls(
        self, bonus_client: TestClient, monkeypatch: pytest.MonkeyPatch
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
        image = _upload(
            bonus_client,
            "images",
            tenant="aurora",
            phone=phone,
            content=PNG_BYTES,
            media_type="image/png",
        )
        monkeypatch.setenv("MEDIA_MAX_TOTAL_BYTES", "10")
        get_settings.cache_clear()
        event_id, payload = _event(
            tenant="aurora",
            phone=phone,
            voice_ref=str(audio["reference"]),
            image_ref=str(image["reference"]),
        )
        response = bonus_client.post(
            "/webhook", json=payload, headers={"X-Eval-Seam": "voice_bangla"}
        )
        assert response.status_code == 413
        assert response.json()["error"] == "payload_too_large"
        assert (
            _query(
                "SELECT id FROM events WHERE event_id = :event_id",
                {"event_id": event_id},
            )
            == []
        )

    def test_media_attachment_count_cap_rejects_excess_combination(
        self, bonus_client: TestClient, monkeypatch: pytest.MonkeyPatch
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
        image = _upload(
            bonus_client,
            "images",
            tenant="aurora",
            phone=phone,
            content=PNG_BYTES,
            media_type="image/png",
        )
        monkeypatch.setenv("MEDIA_MAX_ATTACHMENTS", "1")
        get_settings.cache_clear()
        event_id, payload = _event(
            tenant="aurora",
            phone=phone,
            text="check both",
            voice_ref=str(audio["reference"]),
            image_ref=str(image["reference"]),
        )
        response = bonus_client.post("/webhook", json=payload)
        assert response.status_code == 400
        assert response.json()["error"] == "validation_failed"
        assert (
            _query(
                "SELECT id FROM events WHERE event_id = :event_id",
                {"event_id": event_id},
            )
            == []
        )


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
            "image_reference, image_media_type, vision_checked_at, "
            "is_photo_required "
            "FROM action_requests WHERE order_id = :order_id "
            "ORDER BY created_at DESC LIMIT 1",
            {"order_id": order_id},
        )
        assert rows
        status, verdict, reason, reference, media_type, checked, required = rows[0]
        assert status == "pending_approval"
        assert verdict == "damaged"
        assert reason == "seam_forced_damaged"
        assert reference == image["reference"]
        assert media_type == "image/png"
        assert checked is not None
        assert required is True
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

    @pytest.mark.parametrize(
        "seam,expected_verdict",
        [
            ("vision_not_damaged", "not_damaged"),
            ("vision_uncertain", "uncertain"),
            ("vision_unavailable", "unavailable"),
        ],
    )
    def test_vision_unconfirmed_blocks_refund_request_fail_safe(
        self,
        bonus_client: TestClient,
        offline_llm: OfflineLlmClient,
        seam: str,
        expected_verdict: str,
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
            "/webhook", json=payload, headers={"X-Eval-Seam": seam}
        )
        assert response.status_code == 200, response.text
        assert response.json()["actions"] == []
        assert "photo" in str(response.json()["reply"]).lower()
        rows = _query(
            "SELECT status::text, vision_verdict::text, vision_reason "
            "FROM action_requests WHERE order_id = :order_id "
            "ORDER BY created_at DESC LIMIT 1",
            {"order_id": order_id},
        )
        assert rows == []
        audits = _query(
            "SELECT payload::text FROM audit_events "
            "WHERE action = 'refund_photo_blocked' "
            "ORDER BY id DESC LIMIT 1",
            {},
        )
        assert audits
        assert expected_verdict in str(audits[0][0])

    def test_duplicate_image_replays_without_reassessing(
        self, bonus_client: TestClient
    ) -> None:
        phone = _phone()
        image = _upload(
            bonus_client,
            "images",
            tenant="aurora",
            phone=phone,
            content=PNG_BYTES,
            media_type="image/png",
        )
        counting = _CountingVision()
        application = cast(Any, bonus_client.app)
        application.state.vision_client = counting
        event_id, payload = _event(
            tenant="aurora",
            phone=phone,
            text="hello, please check my order",
            image_ref=str(image["reference"]),
        )
        first = bonus_client.post(
            "/webhook", json=payload, headers={"X-Eval-Seam": "vision_damaged"}
        )
        assert first.status_code == 200, first.text
        replay = bonus_client.post("/webhook", json=payload)
        assert replay.status_code == 200, replay.text
        assert replay.json()["duplicate"] is True
        assert replay.json()["decision_id"] == first.json()["decision_id"]
        assert counting.calls == 0
        decisions = _query(
            "SELECT count(*) FROM decisions d JOIN events e ON e.id = d.event_id "
            "WHERE e.event_id = :event_id",
            {"event_id": event_id},
        )
        assert decisions == [(1,)]

    def test_same_event_id_different_image_is_collision(
        self, bonus_client: TestClient
    ) -> None:
        phone = _phone()
        first_image = _upload(
            bonus_client,
            "images",
            tenant="aurora",
            phone=phone,
            content=PNG_BYTES,
            media_type="image/png",
        )
        second_image = _upload(
            bonus_client,
            "images",
            tenant="aurora",
            phone=phone,
            content=PNG_BYTES + b"1",
            media_type="image/png",
        )
        event_id, payload = _event(
            tenant="aurora",
            phone=phone,
            text="hello, please check my order",
            image_ref=str(first_image["reference"]),
        )
        first = bonus_client.post(
            "/webhook", json=payload, headers={"X-Eval-Seam": "vision_damaged"}
        )
        assert first.status_code == 200, first.text
        collision_payload = dict(payload)
        collision_payload["image_ref"] = str(second_image["reference"])
        collision = bonus_client.post(
            "/webhook",
            json=collision_payload,
            headers={"X-Eval-Seam": "vision_damaged"},
        )
        assert collision.status_code == 400
        assert collision.json()["error"] == "duplicate_collision"
        decisions = _query(
            "SELECT count(*) FROM decisions d JOIN events e ON e.id = d.event_id "
            "WHERE e.event_id = :event_id",
            {"event_id": event_id},
        )
        assert decisions == [(1,)]
        audits = _query(
            "SELECT count(*) FROM audit_events ev JOIN events e "
            "ON e.id = ev.event_id WHERE e.event_id = :event_id "
            "AND ev.action = 'duplicate_collision'",
            {"event_id": event_id},
        )
        assert audits == [(1,)]

    def test_media_collision_and_duplicate_before_decision_commit(
        self, bonus_client: TestClient
    ) -> None:
        phone = _phone()
        first_audio = _upload(
            bonus_client,
            "audio",
            tenant="aurora",
            phone=phone,
            content=WAV_BYTES,
            media_type="audio/wav",
        )
        other_audio = _upload(
            bonus_client,
            "audio",
            tenant="aurora",
            phone=phone,
            content=WAV_BYTES + b"x",
            media_type="audio/wav",
        )
        event_id = f"anl-bonus-race-{uuid.uuid4().hex[:10]}"
        _query(
            "INSERT INTO events (tenant_code, event_id, from_phone_e164, seq, "
            "sent_at, text, status, voice_reference) VALUES "
            "('aurora', :event_id, :phone, 1, CAST(:sent_at AS timestamptz), "
            ":text, 'received', :ref)",
            {
                "event_id": event_id,
                "phone": phone,
                "sent_at": datetime.fromisoformat("2026-12-21T10:00:00+06:00"),
                "text": SEAM_TRANSCRIPT,
                "ref": first_audio["reference"],
            },
        )
        base_payload = {
            "event_id": event_id,
            "tenant": "aurora",
            "from": phone,
            "seq": 1,
            "sent_at": "2026-12-21T10:00:00+06:00",
            "voice_ref": str(first_audio["reference"]),
        }
        collision_payload = dict(base_payload)
        collision_payload["voice_ref"] = str(other_audio["reference"])
        collision = bonus_client.post(
            "/webhook",
            json=collision_payload,
            headers={"X-Eval-Seam": "voice_bangla"},
        )
        assert collision.status_code == 400
        assert collision.json()["error"] == "duplicate_collision"
        audits = _query(
            "SELECT count(*) FROM audit_events ev JOIN events e "
            "ON e.id = ev.event_id WHERE e.event_id = :event_id "
            "AND ev.action = 'duplicate_collision'",
            {"event_id": event_id},
        )
        assert audits == [(1,)]

        def insert_decision() -> None:
            time.sleep(0.2)
            _query(
                "INSERT INTO decisions (event_id, tenant_code, intent, language, "
                "language_confidence, prompt_versions, steps, guardrail_in, "
                "guardrail_out, outcome, reply) SELECT id, 'aurora', 'none', "
                "'bn', 0.9, '{}'::jsonb, '[]'::jsonb, 'pass', 'pass', "
                "'clarified', 'stored reply' FROM events WHERE "
                "event_id = :event_id",
                {"event_id": event_id},
            )

        thread = threading.Thread(target=insert_decision)
        thread.start()
        replay = bonus_client.post(
            "/webhook",
            json=base_payload,
            headers={"X-Eval-Seam": "voice_unavailable"},
        )
        thread.join()
        assert replay.status_code == 200, replay.text
        assert replay.json()["duplicate"] is True
        assert replay.json()["decision_id"].startswith("dec_")
        decisions = _query(
            "SELECT count(*) FROM decisions d JOIN events e ON e.id = d.event_id "
            "WHERE e.event_id = :event_id",
            {"event_id": event_id},
        )
        assert decisions == [(1,)]

    def test_missing_photo_then_followup_creates_and_updates_request(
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
        offline_llm.structured_results.append(
            IntentExtraction(
                intent="refund_request",
                order_refs=[order_id],
                claim="damaged item",
            )
        )
        _event_id, initial = _event(
            tenant="aurora",
            phone=phone,
            text=f"please refund order {order_id}, item is damaged",
        )
        initial_response = bonus_client.post("/webhook", json=initial)
        assert initial_response.status_code == 200, initial_response.text
        assert initial_response.json()["actions"] == []
        assert "photo" in str(initial_response.json()["reply"]).lower()
        rows = _query(
            "SELECT status::text, vision_verdict::text FROM action_requests "
            "WHERE order_id = :order_id ORDER BY created_at DESC LIMIT 1",
            {"order_id": order_id},
        )
        assert rows == []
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
        followup_id = f"anl-bonus-{uuid.uuid4().hex[:10]}"
        followup = {
            "event_id": followup_id,
            "tenant": "aurora",
            "from": phone,
            "seq": 2,
            "sent_at": "2026-12-21T10:01:00+06:00",
            "text": f"refund photo for damaged item {order_id}",
            "image_ref": str(image["reference"]),
        }
        followup_response = bonus_client.post(
            "/webhook", json=followup, headers={"X-Eval-Seam": "vision_damaged"}
        )
        assert followup_response.status_code == 200, followup_response.text
        rows = _query(
            "SELECT status::text, vision_verdict::text, vision_reason, "
            "image_reference, is_photo_required "
            "FROM action_requests WHERE order_id = :order_id "
            "ORDER BY created_at DESC LIMIT 1",
            {"order_id": order_id},
        )
        assert rows == [
            (
                "pending_approval",
                "damaged",
                "seam_forced_damaged",
                image["reference"],
                True,
            )
        ]
        audits = _query(
            "SELECT count(*) FROM audit_events WHERE action = 'vision_checked' "
            "AND action_request_id IN (SELECT id FROM action_requests "
            "WHERE order_id = :order_id)",
            {"order_id": order_id},
        )
        assert audits == [(1,)]
        offline_llm.structured_results.append(
            IntentExtraction(
                intent="refund_request",
                order_refs=[order_id],
                claim="damaged item",
            )
        )
        repeat = {
            "event_id": f"anl-bonus-{uuid.uuid4().hex[:10]}",
            "tenant": "aurora",
            "from": phone,
            "seq": 3,
            "sent_at": "2026-12-21T10:02:00+06:00",
            "text": f"same refund photo for damaged item {order_id}",
            "image_ref": str(image["reference"]),
        }
        repeat_response = bonus_client.post(
            "/webhook", json=repeat, headers={"X-Eval-Seam": "vision_damaged"}
        )
        assert repeat_response.status_code == 200, repeat_response.text
        audits_after = _query(
            "SELECT count(*) FROM audit_events WHERE action = 'vision_checked' "
            "AND action_request_id IN (SELECT id FROM action_requests "
            "WHERE order_id = :order_id)",
            {"order_id": order_id},
        )
        assert audits_after == [(1,)]


class _PricedAsr:
    """Static ASR double returning priced Gemini Transcribe usage."""

    async def transcribe(
        self, *, content: bytes, media_type: str, timeout_s: float
    ) -> AsrTranscript:
        _ = content, media_type, timeout_s
        return AsrTranscript(
            text="আমার অর্ডারটি কোথায়?",
            provider="gemini",
            model="gemini-transcribe-1",
            latency_ms=850,
            prompt_tokens=71,
            completion_tokens=11,
            cached_tokens=0,
        )


class _PricedVision:
    """Static vision double returning priced OpenRouter usage."""

    async def assess(
        self, *, content: bytes, media_type: str, timeout_s: float
    ) -> VisionAssessment:
        _ = content, media_type, timeout_s
        return VisionAssessment(
            verdict=VisionVerdict.DAMAGED,
            reason="visible tear",
            provider="openrouter",
            model="google/gemini-2.5-flash-lite",
            latency_ms=900,
            prompt_tokens=120,
            completion_tokens=20,
            cached_tokens=10,
        )


class TestMediaUsageAndMessageTypes:
    def test_text_only_event_is_classified_as_text(
        self, bonus_client: TestClient
    ) -> None:
        phone = _phone()
        event_id, payload = _event(
            tenant="aurora", phone=phone, text="Where is my order ORD-2001?"
        )
        response = bonus_client.post("/webhook", json=payload)
        assert response.status_code == 200, response.text
        rows = _query(
            "SELECT message_type::text, message_kinds::text[] FROM events "
            "WHERE event_id = :event_id",
            {"event_id": event_id},
        )
        assert rows == [("text", ["text"])]

    def test_media_usage_cost_and_mixed_type_are_persisted(
        self, bonus_client: TestClient
    ) -> None:
        assert bonus_client.app is not None
        application = cast(Any, bonus_client.app)
        application.state.asr_client = _PricedAsr()
        application.state.vision_client = _PricedVision()
        phone = _phone()
        audio = _upload(
            bonus_client,
            "audio",
            tenant="aurora",
            phone=phone,
            content=WAV_BYTES,
            media_type="audio/wav",
        )
        image = _upload(
            bonus_client,
            "images",
            tenant="aurora",
            phone=phone,
            content=PNG_BYTES,
            media_type="image/png",
        )
        event_id, payload = _event(
            tenant="aurora",
            phone=phone,
            text="Please check ORD-2001",
            voice_ref=str(audio["reference"]),
            image_ref=str(image["reference"]),
        )
        response = bonus_client.post("/webhook", json=payload)
        assert response.status_code == 200, response.text
        event_rows = _query(
            "SELECT message_type::text, message_kinds::text[] FROM events "
            "WHERE event_id = :event_id",
            {"event_id": event_id},
        )
        assert event_rows == [("mixed", ["text", "image", "voice"])]
        usage = _query(
            "SELECT call_type::text, provider, model, prompt_version, "
            "prompt_tokens, completion_tokens, cached_tokens, cost_usd::text "
            "FROM llm_usage u JOIN decisions d ON d.id = u.decision_id "
            "JOIN events e ON e.id = d.event_id "
            "WHERE e.event_id = :event_id ORDER BY u.id",
            {"event_id": event_id},
        )
        assert usage == [
            (
                "speech",
                "gemini",
                "gemini-transcribe-1",
                "v1",
                71,
                11,
                0,
                "0.000171",
            ),
            (
                "vision",
                "openrouter",
                "google/gemini-2.5-flash-lite",
                "v1",
                120,
                20,
                10,
                "0.000019",
            ),
        ]
        kpi = _query(
            "SELECT k.cost_usd::text, k.provider_calls, d.prompt_versions::text "
            "FROM kpi_messages k JOIN events e ON e.id = k.event_id "
            "JOIN decisions d ON d.event_id = e.id "
            "WHERE e.event_id = :event_id ORDER BY d.id DESC LIMIT 1",
            {"event_id": event_id},
        )
        assert len(kpi) == 1
        assert kpi[0][0] == "0.000190"
        assert int(str(kpi[0][1])) == 2
        assert '"vision-item-check": "v1"' in str(kpi[0][2])
        assert '"speech-transcribe": "v1"' in str(kpi[0][2])
