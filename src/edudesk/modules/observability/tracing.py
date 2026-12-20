"""Tracing: one trace per ticket run, one generation per LLM call, one span per tool.

Langfuse is reached through its public ingestion API (batched, from a background
thread, so tracing never slows down or breaks a ticket). Without keys the tracer is
a no-op. Cost and tokens are also stored in agent_runs, so the dashboard does not
depend on Langfuse being up.
"""

from __future__ import annotations

import atexit
import queue
import threading
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from functools import lru_cache
from typing import TYPE_CHECKING, Any, Protocol

import httpx

from edudesk.core.config import get_settings
from edudesk.core.logging import get_logger

if TYPE_CHECKING:
    from edudesk.modules.llm.base import Usage

log = get_logger(__name__)


def _now() -> str:
    return datetime.now(UTC).isoformat()


class Tracer(Protocol):
    def trace(
        self,
        *,
        trace_id: str,
        name: str,
        session_id: str | None = None,
        metadata: dict[str, Any] | None = None,
        input: Any = None,
        output: Any = None,
        tags: list[str] | None = None,
    ) -> None: ...

    def generation(
        self,
        *,
        trace_id: str | None,
        name: str,
        model: str,
        input: Any,
        output: Any,
        usage: Usage,
        cost_usd: Decimal,
        latency_ms: int,
    ) -> None: ...

    def span(
        self,
        *,
        trace_id: str | None,
        name: str,
        input: Any,
        output: Any,
        level: str = "DEFAULT",
    ) -> None: ...


class NoopTracer:
    def trace(self, **_: Any) -> None:
        return None

    def generation(self, **_: Any) -> None:
        return None

    def span(self, **_: Any) -> None:
        return None


class LangfuseTracer:
    FLUSH_SECONDS = 2.0
    MAX_BATCH = 50

    def __init__(self, host: str, public_key: str, secret_key: str) -> None:
        self._url = host.rstrip("/") + "/api/public/ingestion"
        self._client = httpx.Client(auth=(public_key, secret_key), timeout=10.0)
        self._queue: queue.Queue[dict[str, Any]] = queue.Queue(maxsize=10_000)
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._loop, name="langfuse", daemon=True)
        self._thread.start()
        atexit.register(self.close)

    def _emit(self, type_: str, body: dict[str, Any]) -> None:
        event = {"id": uuid.uuid4().hex, "timestamp": _now(), "type": type_, "body": body}
        try:
            self._queue.put_nowait(event)
        except queue.Full:  # never block or fail the caller because tracing is behind
            log.warning("langfuse.queue_full")

    def trace(
        self,
        *,
        trace_id: str,
        name: str,
        session_id: str | None = None,
        metadata: dict[str, Any] | None = None,
        input: Any = None,
        output: Any = None,
        tags: list[str] | None = None,
    ) -> None:
        body: dict[str, Any] = {
            "id": trace_id,
            "name": name,
            "timestamp": _now(),
            "sessionId": session_id,
        }
        body |= {"metadata": metadata, "input": input, "output": output, "tags": tags}
        self._emit("trace-create", {k: v for k, v in body.items() if v is not None})

    def generation(
        self,
        *,
        trace_id: str | None,
        name: str,
        model: str,
        input: Any,
        output: Any,
        usage: Usage,
        cost_usd: Decimal,
        latency_ms: int,
    ) -> None:
        if trace_id is None:
            return
        end = datetime.now(UTC)
        self._emit(
            "generation-create",
            {
                "id": uuid.uuid4().hex,
                "traceId": trace_id,
                "name": name,
                "model": model,
                "input": input,
                "output": output,
                "startTime": (end - timedelta(milliseconds=latency_ms)).isoformat(),
                "endTime": end.isoformat(),
                "usageDetails": {"input": usage.input_tokens, "output": usage.output_tokens},
                "costDetails": {"total": float(cost_usd)},
            },
        )

    def span(
        self,
        *,
        trace_id: str | None,
        name: str,
        input: Any,
        output: Any,
        level: str = "DEFAULT",
    ) -> None:
        if trace_id is None:
            return
        now = _now()
        self._emit(
            "span-create",
            {
                "id": uuid.uuid4().hex,
                "traceId": trace_id,
                "name": name,
                "input": input,
                "output": output,
                "level": level,
                "startTime": now,
                "endTime": now,
            },
        )

    def _drain(self) -> list[dict[str, Any]]:
        batch: list[dict[str, Any]] = []
        while len(batch) < self.MAX_BATCH:
            try:
                batch.append(self._queue.get_nowait())
            except queue.Empty:
                break
        return batch

    def _send(self, batch: list[dict[str, Any]]) -> None:
        try:
            r = self._client.post(self._url, json={"batch": batch})
            if r.status_code >= 400:
                log.warning("langfuse.ingest_failed", status=r.status_code, body=r.text[:300])
        except httpx.HTTPError as exc:
            log.warning("langfuse.unreachable", error=str(exc))

    def _loop(self) -> None:
        while not self._stop.wait(self.FLUSH_SECONDS):
            while batch := self._drain():
                self._send(batch)

    def close(self) -> None:
        self._stop.set()
        while batch := self._drain():
            self._send(batch)


@lru_cache
def get_tracer() -> Tracer:
    s = get_settings()
    if s.langfuse_public_key and s.langfuse_secret_key:
        return LangfuseTracer(
            s.langfuse_host, s.langfuse_public_key, s.langfuse_secret_key.get_secret_value()
        )
    return NoopTracer()
