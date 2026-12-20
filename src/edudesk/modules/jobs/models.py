"""Background jobs, stored in Postgres.

Why not Redis + Celery? The job row is written in the same transaction as the ticket
that needs it (a transactional outbox for free: no "ticket saved but job lost" or
"job queued for a ticket that rolled back"). Workers claim with
`FOR UPDATE SKIP LOCKED`, which handles thousands of jobs per second, far beyond a
support desk's volume. And it runs everywhere Postgres runs, Windows included.
"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import CheckConstraint, DateTime, Index, Integer, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from edudesk.core.db import Base, TenantScoped, Timestamped, UUIDPk


class JobStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    DEAD = "dead"  # retries exhausted: the dead-letter queue


class Job(UUIDPk, TenantScoped, Timestamped, Base):
    __tablename__ = "jobs"
    __table_args__ = (
        CheckConstraint("status IN ('queued', 'running', 'succeeded', 'dead')", name="status"),
        # The claim query: next runnable job. Partial, so finished jobs cost nothing.
        Index(
            "ix_jobs_runnable",
            "run_after",
            postgresql_where="status IN ('queued', 'running')",
        ),
        # At most one live job per dedupe key (e.g. one "process" per ticket).
        Index(
            "uq_jobs_dedupe_key_live",
            "dedupe_key",
            unique=True,
            postgresql_where="dedupe_key IS NOT NULL AND status IN ('queued', 'running')",
        ),
    )

    kind: Mapped[str] = mapped_column(String(64), nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    status: Mapped[str] = mapped_column(
        String(16), server_default=JobStatus.QUEUED.value, nullable=False
    )
    dedupe_key: Mapped[str | None] = mapped_column(String(200))
    attempts: Mapped[int] = mapped_column(Integer, server_default="0", nullable=False)
    max_attempts: Mapped[int] = mapped_column(Integer, server_default="5", nullable=False)
    run_after: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    locked_by: Mapped[str | None] = mapped_column(String(100))
    last_error: Mapped[str | None] = mapped_column(Text)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
