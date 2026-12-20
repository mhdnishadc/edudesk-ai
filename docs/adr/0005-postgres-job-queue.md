# ADR 0005: A Postgres job queue instead of Redis + Celery

**Status:** accepted · **Date:** 2026-12-20 · **Supersedes:** the Redis/Celery plan in the Week 1 README

## Context
Tickets arrive over HTTP and must be triaged asynchronously (LLM calls take seconds). The
first plan was Celery on Redis. Two problems: Celery does not support Windows, where the team
develops, and a separate broker creates a dual-write problem: the ticket commits in Postgres
but the enqueue to Redis can fail (lost work), or the enqueue succeeds and the ticket
transaction rolls back (a job for a ticket that does not exist).

## Decision
- Jobs are rows in a `jobs` table, inserted **in the same transaction** as the ticket
  (a transactional outbox with no relay).
- Workers claim with `UPDATE ... WHERE id IN (SELECT ... FOR UPDATE SKIP LOCKED)`: concurrent
  workers never take the same job and never block each other.
- Each claim takes a lease (`locked_until`). A worker that crashes mid-job loses its lease and
  the job becomes claimable again.
- Failures retry with exponential backoff (2^attempt s, capped at 10 min). After
  `max_attempts`, or on a non-retryable error, the job is **dead-lettered** (`status=dead`) and
  the owning module's `on_dead` hook escalates the ticket to a human. Operators can re-queue
  a dead job (`POST /v1/jobs/{id}/retry`).
- A partial unique index on `dedupe_key` (live jobs only) makes "process this ticket" enqueue
  at most once, even under webhook redelivery.

## Consequences
- \+ One fewer service to run, secure and back up; runs anywhere Postgres runs.
- \+ Exactly-once enqueue relative to the business data.
- − Throughput is bounded by Postgres (thousands of jobs/s with SKIP LOCKED: far above a
  support desk's volume). Past that, swap `jobs/queue.py` for a broker; handlers do not change.
- − Polling adds up to `WORKER_POLL_SECONDS` of latency. `LISTEN/NOTIFY` can remove it later.
