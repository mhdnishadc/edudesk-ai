"""Enqueue, claim, complete and fail jobs.

`enqueue` joins the caller's transaction on purpose (transactional outbox). The
other functions are called by the worker, each in its own short transaction.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session, aliased

from edudesk.modules.jobs.models import Job, JobStatus
from edudesk.modules.tenants.service import TenantContext

MAX_BACKOFF_SECONDS = 600


@dataclass(frozen=True, slots=True)
class ClaimedJob:
    id: uuid.UUID
    tenant_id: uuid.UUID
    kind: str
    payload: dict[str, Any]
    attempts: int
    max_attempts: int


def enqueue(
    session: Session,
    tenant: TenantContext,
    kind: str,
    payload: dict[str, Any],
    *,
    dedupe_key: str | None = None,
    max_attempts: int = 5,
    delay_seconds: float = 0,
) -> uuid.UUID | None:
    """Add a job in the caller's transaction. Returns None when a live job with the
    same dedupe key already exists (the enqueue is then a no-op)."""
    values: dict[str, Any] = {
        "tenant_id": tenant.tenant_id,
        "kind": kind,
        "payload": payload,
        "dedupe_key": dedupe_key,
        "max_attempts": max_attempts,
    }
    if delay_seconds:
        values["run_after"] = datetime.now(UTC) + timedelta(seconds=delay_seconds)
    stmt = insert(Job).values(**values)
    if dedupe_key:
        stmt = stmt.on_conflict_do_nothing(
            index_elements=["dedupe_key"],
            index_where=text("dedupe_key IS NOT NULL AND status IN ('queued', 'running')"),
        )
    return session.execute(stmt.returning(Job.id)).scalar_one_or_none()


def claim(session: Session, *, worker_id: str, limit: int, lease_seconds: int) -> list[ClaimedJob]:
    """Atomically take up to `limit` runnable jobs. A job whose lease expired (its
    worker crashed mid-run) is runnable again, so nothing is lost on a crash."""
    now = func.now()
    runnable = (
        select(Job.id)
        .where(
            ((Job.status == JobStatus.QUEUED) & (Job.run_after <= now))
            | ((Job.status == JobStatus.RUNNING) & (Job.locked_until < now))
        )
        .order_by(Job.run_after)
        .limit(limit)
        .with_for_update(skip_locked=True)
        .scalar_subquery()
    )
    rows = session.execute(
        update(Job)
        .where(Job.id.in_(runnable))
        .values(
            status=JobStatus.RUNNING,
            attempts=Job.attempts + 1,
            locked_by=worker_id,
            locked_until=now + timedelta(seconds=lease_seconds),
        )
        .returning(Job.id, Job.tenant_id, Job.kind, Job.payload, Job.attempts, Job.max_attempts)
    ).all()
    return [ClaimedJob(*row) for row in rows]


def complete(session: Session, job_id: uuid.UUID) -> None:
    session.execute(
        update(Job)
        .where(Job.id == job_id)
        .values(status=JobStatus.SUCCEEDED, finished_at=func.now(), locked_until=None)
    )


def fail(session: Session, job: ClaimedJob, error: str, *, retryable: bool = True) -> bool:
    """Record a failure. Retries with exponential backoff; returns True when the job
    is now dead (retries exhausted or not retryable)."""
    dead = not retryable or job.attempts >= job.max_attempts
    values: dict[str, Any] = {"last_error": error[:4000], "locked_until": None}
    if dead:
        values |= {"status": JobStatus.DEAD, "finished_at": func.now()}
    else:
        backoff = min(2**job.attempts, MAX_BACKOFF_SECONDS)
        values |= {
            "status": JobStatus.QUEUED,
            "run_after": func.now() + timedelta(seconds=backoff),
        }
    session.execute(update(Job).where(Job.id == job.id).values(**values))
    return dead


def retry_dead(session: Session, tenant: TenantContext, job_id: uuid.UUID) -> bool:
    """Operator action: put a dead-lettered job back on the queue. Refused (False) when
    a newer live job with the same dedupe key exists: that one already does the work."""
    live = aliased(Job)
    newer_live = (
        select(live.id)
        .where(
            live.dedupe_key == Job.dedupe_key,
            live.status.in_([JobStatus.QUEUED, JobStatus.RUNNING]),
        )
        .exists()
    )
    result = session.execute(
        update(Job)
        .where(
            Job.id == job_id,
            Job.tenant_id == tenant.tenant_id,
            Job.status == JobStatus.DEAD,
            (Job.dedupe_key.is_(None)) | ~newer_live,
        )
        .values(status=JobStatus.QUEUED, attempts=0, run_after=func.now(), finished_at=None)
    )
    return bool(result.rowcount)  # type: ignore[attr-defined]


def counts(session: Session, tenant: TenantContext) -> dict[str, int]:
    rows = session.execute(
        select(Job.status, func.count())
        .where(Job.tenant_id == tenant.tenant_id)
        .group_by(Job.status)
    ).all()
    return {status: n for status, n in rows}
