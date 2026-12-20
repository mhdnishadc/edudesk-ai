"""The background worker: `edudesk worker`.

Polls the jobs table, runs handlers in a thread pool and records the outcome.
Handlers are registered by kind (see `register`); a module that owns a job kind
registers its handler at import time, so the worker knows nothing about tickets.
"""

from __future__ import annotations

import os
import signal
import socket
import threading
import uuid
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass
from types import FrameType

import structlog

from edudesk.core.db import session_scope
from edudesk.core.logging import get_logger
from edudesk.modules.jobs import queue
from edudesk.modules.jobs.queue import ClaimedJob
from edudesk.modules.tenants.service import TenantContext

log = get_logger(__name__)


class PermanentJobError(Exception):
    """Raise from a handler when retrying cannot help (bad payload, missing row)."""


@dataclass(frozen=True, slots=True)
class JobHandler:
    run: Callable[[TenantContext, dict[str, object]], None]
    # Called once when the job is dead-lettered, e.g. to escalate the ticket to a human.
    on_dead: Callable[[TenantContext, dict[str, object], str], None] | None = None


_HANDLERS: dict[str, JobHandler] = {}


def register(kind: str, handler: JobHandler) -> None:
    _HANDLERS[kind] = handler


def handlers() -> dict[str, JobHandler]:
    return dict(_HANDLERS)


def run_one(job: ClaimedJob) -> None:
    """Execute a claimed job and record success, retry or dead-letter."""
    handler = _HANDLERS.get(job.kind)
    tenant = TenantContext(tenant_id=job.tenant_id, slug="")
    structlog.contextvars.bind_contextvars(job_id=str(job.id), job_kind=job.kind)
    try:
        if handler is None:
            raise PermanentJobError(f"no handler for job kind {job.kind!r}")
        handler.run(tenant, job.payload)
    except Exception as exc:
        retryable = not isinstance(exc, PermanentJobError)
        error = f"{type(exc).__name__}: {exc}"
        with session_scope() as s:
            dead = queue.fail(s, job, error, retryable=retryable)
        log.error("job.failed", attempt=job.attempts, dead=dead, error=error, exc_info=True)
        if dead and handler and handler.on_dead:
            try:
                handler.on_dead(tenant, job.payload, error)
            except Exception:
                log.exception("job.on_dead_failed")
        return
    finally:
        structlog.contextvars.unbind_contextvars("job_id", "job_kind")
    with session_scope() as s:
        queue.complete(s, job.id)
    log.info("job.succeeded", job_id=str(job.id), kind=job.kind, attempt=job.attempts)


def drain(*, limit: int = 100, lease_seconds: int = 300) -> int:
    """Run every runnable job synchronously, in this thread, until the queue is empty.
    Used by tests, evals and the `--once` CLI flag."""
    done = 0
    while done < limit:
        with session_scope() as s:
            jobs = queue.claim(s, worker_id="drain", limit=1, lease_seconds=lease_seconds)
        if not jobs:
            break
        run_one(jobs[0])
        done += 1
    return done


class Worker:
    def __init__(self, *, concurrency: int, poll_seconds: float, lease_seconds: int) -> None:
        self.id = f"{socket.gethostname()}-{os.getpid()}-{uuid.uuid4().hex[:4]}"
        self._concurrency = concurrency
        self._poll = poll_seconds
        self._lease = lease_seconds
        self._stop = threading.Event()
        self._pool = ThreadPoolExecutor(max_workers=concurrency, thread_name_prefix="job")
        self._inflight: set[Future[None]] = set()
        self._lock = threading.Lock()

    def stop(self, *_: object) -> None:
        if not self._stop.is_set():
            log.info("worker.stopping", worker=self.id)
        self._stop.set()

    def _install_signal_handlers(self) -> None:
        def handler(signum: int, frame: FrameType | None) -> None:
            self.stop()

        signal.signal(signal.SIGINT, handler)
        signal.signal(signal.SIGTERM, handler)
        if hasattr(signal, "SIGBREAK"):  # Windows Ctrl+Break
            signal.signal(signal.SIGBREAK, handler)

    def _done(self, fut: Future[None]) -> None:
        with self._lock:
            self._inflight.discard(fut)

    def run(self, *, install_signals: bool = True) -> None:
        if install_signals:
            self._install_signal_handlers()
        log.info("worker.started", worker=self.id, kinds=sorted(_HANDLERS))
        while not self._stop.is_set():
            with self._lock:
                free = self._concurrency - len(self._inflight)
            claimed: list[ClaimedJob] = []
            if free > 0:
                try:
                    with session_scope() as s:
                        claimed = queue.claim(
                            s, worker_id=self.id, limit=free, lease_seconds=self._lease
                        )
                except Exception:
                    log.exception("worker.claim_failed")  # DB blip: back off and retry
            for job in claimed:
                fut = self._pool.submit(run_one, job)
                with self._lock:
                    self._inflight.add(fut)
                fut.add_done_callback(self._done)
            if not claimed:
                self._stop.wait(self._poll)
        # Graceful shutdown: finish what is running; unstarted work stays queued.
        self._pool.shutdown(wait=True)
        log.info("worker.stopped", worker=self.id)
