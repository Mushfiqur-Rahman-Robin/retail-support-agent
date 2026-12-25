"""Transactional outbox claim, dispatch, recovery and prune (ED-02, ED-34).

Jobs are claimed in batches with FOR UPDATE SKIP LOCKED and a lease, so a
crashed worker's job becomes claimable again when the lease expires.
Retryable job failures set run_after with backoff and fail after bounded
attempts. The recovery sweep enqueues a resume job for every pending or
unknown refund without an active job. The prune job removes completed rows
older than the configured retention window.
"""

import asyncio
import time
from datetime import UTC, datetime, timedelta
from typing import cast
from uuid import uuid4

from pydantic import BaseModel, ConfigDict
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from src.config import Settings
from src.domain.failure_seam import failure_seam_session
from src.infrastructure.media_repository import MediaRepository
from src.observability import get_logger
from src.workers.refund_executor import PaymentGateway, process_refund_action

logger = get_logger(__name__)

WORKER_POLL_INTERVAL_SECONDS: float = 0.2
"""How often the worker loop polls for claimable outbox jobs."""

RECOVERY_SWEEP_INTERVAL_SECONDS: float = 30.0
"""How often the scheduled recovery sweep runs (plus once at startup)."""

OUTBOX_MAX_ATTEMPTS: int = 5
"""Bounded job level retries before the job row is marked failed."""

OUTBOX_BACKOFF_BASE_SECONDS: float = 0.5
"""Exponential backoff base for retried outbox jobs."""

CLAIM_OUTBOX_SQL = text(
    """
    WITH candidates AS (
        SELECT id
        FROM outbox
        WHERE (status = 'pending' AND run_after <= now())
           OR (status = 'claimed' AND claim_expires_at <= now())
        ORDER BY id
        LIMIT :batch
        FOR UPDATE SKIP LOCKED
    )
    UPDATE outbox o
    SET status = 'claimed',
        claimed_by = :worker_id,
        claim_expires_at = now() + (:lease * interval '1 second'),
        attempts = o.attempts + 1
    FROM candidates c
    WHERE o.id = c.id
    RETURNING o.id, o.topic, o.payload, o.attempts
    """
)

FINISH_OUTBOX_SQL = text(
    """
    UPDATE outbox
    SET status = 'done', finished_at = now(), claimed_by = NULL,
        claim_expires_at = NULL
    WHERE id = :job_id
      AND claimed_by = :worker_id
      AND status = 'claimed'
    """
)

RETRY_OUTBOX_SQL = text(
    """
    UPDATE outbox
    SET status = :next_status,
        run_after = :run_after,
        finished_at = :finished_at,
        claimed_by = NULL,
        claim_expires_at = NULL
    WHERE id = :job_id
      AND claimed_by = :worker_id
      AND status = 'claimed'
    """
)

PRUNE_OUTBOX_SQL = text(
    """
    DELETE FROM outbox
    WHERE status IN ('done', 'failed')
      AND finished_at IS NOT NULL
      AND finished_at < :cutoff
    """
)

RECOVERY_SWEEP_SQL = text(
    """
    INSERT INTO outbox (topic, payload, status, run_after)
    SELECT 'refund_recover',
           jsonb_build_object('action_request_id', a.id::text),
           'pending',
           now()
    FROM action_requests a
    WHERE a.status IN ('provider_pending', 'provider_unknown')
      AND (a.next_retry_at IS NULL OR a.next_retry_at <= now())
      AND NOT EXISTS (
          SELECT 1
          FROM outbox o
          WHERE o.topic IN ('refund_execute', 'refund_recover')
            AND o.payload->>'action_request_id' = a.id::text
            AND o.status IN ('pending', 'claimed')
            AND (
                o.status = 'pending'
                OR (o.claim_expires_at IS NOT NULL AND o.claim_expires_at > now())
            )
      )
    RETURNING id
    """
)


class ClaimedJob(BaseModel):
    """One claimed outbox row with its decoded payload."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: int
    topic: str
    payload: dict[str, object]
    attempts: int


class JobRetryableError(Exception):
    """A job level transient failure that should be retried with backoff."""


def _decode_payload(raw: object) -> dict[str, object]:
    """Decode a jsonb payload value into a typed mapping."""
    if isinstance(raw, dict):
        return cast(dict[str, object], raw)
    return {}


async def claim_outbox_batch(
    engine: AsyncEngine,
    settings: Settings,
    worker_id: str,
    batch_size: int | None = None,
) -> list[ClaimedJob]:
    """Claim up to a configured batch of runnable outbox jobs."""
    limit = settings.outbox_claim_batch if batch_size is None else batch_size
    async with engine.begin() as connection:
        rows = await connection.execute(
            CLAIM_OUTBOX_SQL,
            {
                "batch": limit,
                "worker_id": worker_id,
                "lease": settings.outbox_lease_s,
            },
        )
        claimed: list[ClaimedJob] = []
        for row in rows.fetchall():
            claimed.append(
                ClaimedJob(
                    id=int(row.id),
                    topic=str(row.topic),
                    payload=_decode_payload(row.payload),
                    attempts=int(row.attempts),
                )
            )
        return claimed


async def finish_outbox_job(engine: AsyncEngine, job_id: int, worker_id: str) -> None:
    """Mark one owned outbox job completed; a lost lease updates nothing."""
    async with engine.begin() as connection:
        result = await connection.execute(
            FINISH_OUTBOX_SQL, {"job_id": job_id, "worker_id": worker_id}
        )
        if int(result.rowcount or 0) == 0:
            logger.warning("outbox.ownership_lost", job_id=job_id, worker_id=worker_id)


async def fail_or_retry_outbox_job(
    engine: AsyncEngine, job: ClaimedJob, worker_id: str
) -> None:
    """Requeue a failed owned job with backoff or mark it failed."""
    if job.attempts >= OUTBOX_MAX_ATTEMPTS:
        next_status = "failed"
        next_run = datetime.now(UTC)
        finished_at: datetime | None = datetime.now(UTC)
    else:
        next_status = "pending"
        next_run = datetime.now(UTC) + timedelta(
            seconds=OUTBOX_BACKOFF_BASE_SECONDS * (2 ** (job.attempts - 1))
        )
        finished_at = None
    async with engine.begin() as connection:
        result = await connection.execute(
            RETRY_OUTBOX_SQL,
            {
                "job_id": job.id,
                "next_status": next_status,
                "run_after": next_run,
                "finished_at": finished_at,
                "worker_id": worker_id,
            },
        )
        if int(result.rowcount or 0) == 0:
            logger.warning("outbox.ownership_lost", job_id=job.id, worker_id=worker_id)


async def run_outbox_prune(engine: AsyncEngine, settings: Settings) -> int:
    """Delete completed outbox rows older than the retention window."""
    cutoff = datetime.now(UTC) - timedelta(hours=settings.outbox_retention_hours)
    async with engine.begin() as connection:
        rows = await connection.execute(PRUNE_OUTBOX_SQL, {"cutoff": cutoff})
        await MediaRepository(connection).delete_expired()
        return int(rows.rowcount or 0)


async def run_recovery_sweep(engine: AsyncEngine, settings: Settings) -> int:
    """Enqueue recovery jobs for pending and unknown refunds (R2)."""
    _ = settings
    async with engine.begin() as connection:
        rows = await connection.execute(RECOVERY_SWEEP_SQL)
        return len(rows.fetchall())


async def _dispatch_job(
    engine: AsyncEngine,
    settings: Settings,
    gateway: PaymentGateway,
    job: ClaimedJob,
    worker_id: str,
) -> None:
    """Execute one claimed job according to its topic."""
    if job.topic in {"refund_execute", "refund_recover"}:
        raw_id = job.payload.get("action_request_id")
        if not isinstance(raw_id, str) or not raw_id:
            raise JobRetryableError("refund job missing action_request_id")
        raw_seam = job.payload.get("failure_seam")
        seam = raw_seam if isinstance(raw_seam, str) else None
        with failure_seam_session(seam):
            await process_refund_action(
                engine,
                settings,
                gateway,
                raw_id,
                worker_id=worker_id,
            )
        return
    if job.topic == "outbox_prune":
        await run_outbox_prune(engine, settings)
        return
    raise JobRetryableError(f"unknown outbox topic: {job.topic}")


async def run_outbox_once(
    engine: AsyncEngine,
    settings: Settings,
    gateway: PaymentGateway,
    *,
    worker_id: str | None = None,
) -> int:
    """Claim and process one batch of outbox jobs, returning the count."""
    chosen_worker = worker_id or f"worker-{uuid4().hex[:12]}"
    jobs = await claim_outbox_batch(engine, settings, chosen_worker)
    for job in jobs:
        try:
            await _dispatch_job(engine, settings, gateway, job, chosen_worker)
        except asyncio.CancelledError:
            raise
        except Exception as error:  # noqa: BLE001 - worker logs and requeues
            logger.error(
                "outbox.job_failed",
                job_id=job.id,
                topic=job.topic,
                attempts=job.attempts,
                error_type=type(error).__name__,
            )
            await fail_or_retry_outbox_job(engine, job, chosen_worker)
        else:
            await finish_outbox_job(engine, job.id, chosen_worker)
    return len(jobs)


async def worker_loop(
    engine: AsyncEngine,
    settings: Settings,
    gateway: PaymentGateway,
) -> None:
    """Run outbox processing, scheduled recovery and prune until cancelled."""
    worker_id = f"worker-{uuid4().hex[:12]}"
    last_recovery = time.monotonic()
    last_prune = time.monotonic()
    while True:
        try:
            await run_outbox_once(engine, settings, gateway, worker_id=worker_id)
            now = time.monotonic()
            if now - last_recovery >= RECOVERY_SWEEP_INTERVAL_SECONDS:
                await run_recovery_sweep(engine, settings)
                last_recovery = now
            if now - last_prune >= settings.outbox_prune_interval_s:
                await run_outbox_prune(engine, settings)
                last_prune = now
            await asyncio.sleep(WORKER_POLL_INTERVAL_SECONDS)
        except asyncio.CancelledError:
            raise
        except Exception as error:  # noqa: BLE001 - worker loop stays alive
            logger.error(
                "outbox.loop_error",
                error_type=type(error).__name__,
            )
            await asyncio.sleep(WORKER_POLL_INTERVAL_SECONDS)
