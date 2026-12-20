from datetime import timedelta

import pytest
from sqlalchemy import select

from edudesk.modules.jobs import queue
from edudesk.modules.jobs.models import Job, JobStatus

pytestmark = pytest.mark.integration


def test_dedupe_claim_backoff_and_dead_letter(db_session, make_tenant) -> None:  # type: ignore[no-untyped-def]
    ctx, _ = make_tenant()
    first = queue.enqueue(db_session, ctx, "k", {"n": 1}, dedupe_key="k:1", max_attempts=2)
    assert first is not None
    assert queue.enqueue(db_session, ctx, "k", {"n": 1}, dedupe_key="k:1") is None

    [job] = queue.claim(db_session, worker_id="w", limit=10, lease_seconds=60)
    assert (job.id, job.attempts) == (first, 1)
    assert queue.claim(db_session, worker_id="w2", limit=10, lease_seconds=60) == []

    assert queue.fail(db_session, job, "boom") is False  # retried later, with backoff
    row = db_session.get(Job, first)
    db_session.refresh(row)
    assert row.status == JobStatus.QUEUED and row.last_error == "boom"
    assert queue.claim(db_session, worker_id="w", limit=10, lease_seconds=60) == []  # not yet

    row.run_after = row.created_at  # make it due now
    db_session.flush()
    [again] = queue.claim(db_session, worker_id="w", limit=10, lease_seconds=60)
    assert queue.fail(db_session, again, "boom again") is True
    db_session.refresh(row)
    assert row.status == JobStatus.DEAD

    # An operator can retry it...
    assert queue.retry_dead(db_session, ctx, first) is True
    [revived] = queue.claim(db_session, worker_id="w", limit=1, lease_seconds=60)
    assert revived.id == first and revived.attempts == 1
    queue.fail(db_session, revived, "still broken", retryable=False)
    # ...and a dead job no longer blocks its dedupe key; with a newer live job queued,
    # reviving the old one is refused instead of breaking the unique index.
    assert queue.enqueue(db_session, ctx, "k", {"n": 2}, dedupe_key="k:1") is not None
    assert queue.retry_dead(db_session, ctx, first) is False


def test_expired_lease_is_reclaimed(db_session, make_tenant) -> None:  # type: ignore[no-untyped-def]
    ctx, _ = make_tenant()
    job_id = queue.enqueue(db_session, ctx, "k", {})
    queue.claim(db_session, worker_id="crashed", limit=1, lease_seconds=60)
    row = db_session.scalar(select(Job).where(Job.id == job_id))
    row.locked_until = row.created_at - timedelta(seconds=1)  # lease ran out: worker died
    db_session.flush()
    [job] = queue.claim(db_session, worker_id="w", limit=1, lease_seconds=60)
    assert job.id == job_id and job.attempts == 2
