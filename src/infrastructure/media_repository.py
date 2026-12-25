"""Media upload persistence scoped by customer identity (ED-52, ED-53).

Raw bytes are stored only behind an unguessable reference and always queried
with the tenant and normalized phone pair, so one customer can never read or
reuse another customer's upload. The repository stores bytes for a bounded
retention window and the worker prune path removes expired rows.
"""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from src.domain.media import (
    MediaContent,
    MediaKind,
    MediaUploadInfo,
)

SELECT_TENANT_SQL = text("SELECT code FROM tenants WHERE code = :code")

INSERT_MEDIA_UPLOAD_SQL = text(
    """
    INSERT INTO media_uploads (id, tenant_code, phone_e164, kind, media_type,
                               size_bytes, sha256, content)
    VALUES (CAST(:id AS uuid), :tenant_code, :phone_e164,
            CAST(:kind AS media_kind), :media_type, :size_bytes, :sha256,
            :content)
    """
)

SELECT_MEDIA_UPLOAD_SQL = text(
    """
    SELECT id::text, tenant_code, phone_e164, kind::text, media_type, content
    FROM media_uploads
    WHERE id = CAST(:reference AS uuid)
      AND tenant_code = :tenant_code
      AND phone_e164 = :phone_e164
      AND kind = CAST(:kind AS media_kind)
    """
)

DELETE_EXPIRED_MEDIA_SQL = text("DELETE FROM media_uploads WHERE created_at < :cutoff")

MEDIA_UPLOAD_RETENTION_HOURS: int = 24
"""How long a customer upload reference stays available before pruning."""


class MediaRepository:
    """Tenant and phone scoped persistence for media upload references."""

    def __init__(self, connection: AsyncConnection) -> None:
        """Bind the repository to one transaction connection."""
        self._connection = connection

    async def tenant_exists(self, tenant_code: str) -> bool:
        """Whether the tenant code exists for upload admission."""
        rows = await self._connection.execute(SELECT_TENANT_SQL, {"code": tenant_code})
        return rows.first() is not None

    async def insert_upload(
        self,
        *,
        tenant_code: str,
        phone_e164: str,
        kind: MediaKind,
        media_type: str,
        content: bytes,
        sha256: str,
    ) -> MediaUploadInfo:
        """Store one validated upload and return its reference metadata."""
        reference = str(uuid4())
        await self._connection.execute(
            INSERT_MEDIA_UPLOAD_SQL,
            {
                "id": reference,
                "tenant_code": tenant_code,
                "phone_e164": phone_e164,
                "kind": kind.value,
                "media_type": media_type,
                "size_bytes": len(content),
                "sha256": sha256,
                "content": content,
            },
        )
        return MediaUploadInfo(
            reference=reference,
            kind=kind,
            media_type=media_type,
            size_bytes=len(content),
            sha256=sha256,
        )

    async def get_upload(
        self,
        *,
        reference: str,
        tenant_code: str,
        phone_e164: str,
        kind: MediaKind,
    ) -> MediaContent | None:
        """Read one upload only when the owner identity and kind match."""
        rows = await self._connection.execute(
            SELECT_MEDIA_UPLOAD_SQL,
            {
                "reference": reference,
                "tenant_code": tenant_code,
                "phone_e164": phone_e164,
                "kind": kind.value,
            },
        )
        row = rows.first()
        if row is None:
            return None
        raw_content = row.content
        if isinstance(raw_content, bytes):
            content = raw_content
        elif isinstance(raw_content, bytearray):
            content = bytes(raw_content)
        elif isinstance(raw_content, memoryview):
            content = raw_content.tobytes()
        else:
            return None
        return MediaContent(
            reference=str(row.id),
            tenant_code=str(row.tenant_code),
            phone_e164=str(row.phone_e164),
            kind=MediaKind(str(row.kind)),
            media_type=str(row.media_type),
            content=content,
        )

    async def delete_expired(self, *, now: datetime | None = None) -> int:
        """Remove uploads older than the bounded retention window."""
        current = now or datetime.now(UTC)
        cutoff = current - timedelta(hours=MEDIA_UPLOAD_RETENTION_HOURS)
        result = await self._connection.execute(
            DELETE_EXPIRED_MEDIA_SQL, {"cutoff": cutoff}
        )
        return int(result.rowcount or 0)
