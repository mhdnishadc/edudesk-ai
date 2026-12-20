"""Runs the ticket graph: start, resume after approval, crash recovery, escalation.

This is where the agents module plugs into the job queue: it registers handlers for
the job kinds the tickets module enqueues.
"""

from __future__ import annotations

import threading
import uuid
from typing import Any

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Command
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from edudesk.core.config import get_settings
from edudesk.core.db import session_scope
from edudesk.core.logging import get_logger
from edudesk.modules.agents.graph import TicketState, build_graph
from edudesk.modules.agents.guardrails import GuardrailTripped
from edudesk.modules.agents.heuristics import register_fake_responders
from edudesk.modules.jobs.worker import JobHandler, PermanentJobError, register
from edudesk.modules.llm.base import LLMRefusalError
from edudesk.modules.notifications.service import notify_slack
from edudesk.modules.observability.tracing import get_tracer
from edudesk.modules.tenants.service import TenantContext
from edudesk.modules.tickets import service as tickets
from edudesk.modules.tickets.models import MessageRole, TicketStatus

log = get_logger(__name__)

_lock = threading.Lock()
_graph: CompiledStateGraph[Any, Any, Any, Any] | None = None
_pool: ConnectionPool[Any] | None = None


def _conninfo() -> str:
    # SQLAlchemy URL -> libpq URL for psycopg.
    return get_settings().database_url.replace("postgresql+psycopg://", "postgresql://", 1)


def _checkpointer() -> PostgresSaver:
    global _pool
    if _pool is None:
        _pool = ConnectionPool(
            _conninfo(),
            min_size=1,
            max_size=max(2, get_settings().worker_concurrency),
            kwargs={"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row},
            open=True,
        )
    return PostgresSaver(_pool)


def setup_checkpointer() -> None:
    """Create/upgrade LangGraph's checkpoint tables (idempotent)."""
    _checkpointer().setup()


def graph() -> CompiledStateGraph[Any, Any, Any, Any]:
    global _graph
    with _lock:
        if _graph is None:
            register_fake_responders()
            _graph = build_graph().compile(checkpointer=_checkpointer())
        return _graph


def reset() -> None:
    """Drop the cached graph and pool (tests switch databases between sessions)."""
    global _graph, _pool
    with _lock:
        _graph = None
        if _pool is not None:
            _pool.close()
            _pool = None


def _config(ticket_id: uuid.UUID) -> RunnableConfig:
    return {"configurable": {"thread_id": str(ticket_id)}, "recursion_limit": 25}


def _escalate(tenant: TenantContext, ticket_id: uuid.UUID, reason: str) -> None:
    with session_scope() as s:
        tickets.add_message(
            s, tenant, ticket_id, role=MessageRole.SYSTEM, content=f"Escalated to a human: {reason}"
        )
        tickets.set_status(s, tenant, ticket_id, TicketStatus.ESCALATED)
    notify_slack(
        f":rotating_light: *Escalated* ticket {ticket_id}", fields={"Reason": reason[:500]}
    )


def _invoke(ticket_id: uuid.UUID, payload: Any) -> dict[str, Any]:
    try:
        result = graph().invoke(payload, _config(ticket_id))
    except (GuardrailTripped, LLMRefusalError) as exc:
        # Not worth retrying: the job is dead-lettered and `_dead` escalates it.
        raise PermanentJobError(f"{type(exc).__name__}: {exc}") from exc
    return dict(result) if isinstance(result, dict) else {}


def process_ticket(tenant: TenantContext, payload: dict[str, Any]) -> None:
    ticket_id = uuid.UUID(str(payload["ticket_id"]))
    g = graph()
    cfg = _config(ticket_id)
    if payload.get("restart"):
        g.checkpointer.delete_thread(str(ticket_id))  # type: ignore[union-attr]
    snapshot = g.get_state(cfg)
    if snapshot.next and not payload.get("restart"):
        if snapshot.interrupts:
            log.info("ticket.already_waiting", ticket_id=str(ticket_id))
            return
        # A previous attempt crashed mid-graph: continue from the last checkpoint
        # instead of paying for the finished LLM steps again.
        log.info("ticket.resume_after_crash", ticket_id=str(ticket_id), next=snapshot.next)
        _invoke(ticket_id, None)
        return

    with session_scope() as s:
        try:
            t = tickets.get_ticket(s, tenant, ticket_id)
        except tickets.TicketNotFoundError as exc:
            raise PermanentJobError(f"ticket {ticket_id} not found") from exc
        state: TicketState = {
            "tenant_id": str(tenant.tenant_id),
            "ticket_id": str(ticket_id),
            "trace_id": uuid.uuid4().hex,
            "subject": t.subject,
            "body": t.body,
            "requester_email": t.requester_email,
            "steps": 0,
            "cost_usd": 0.0,
        }
    get_tracer().trace(
        trace_id=state["trace_id"],
        name="ticket",
        session_id=str(ticket_id),
        metadata={"tenant_id": state["tenant_id"]},
        input={"subject": state["subject"]},
    )
    result = _invoke(ticket_id, state)
    log.info("ticket.processed", ticket_id=str(ticket_id), outcome=result.get("outcome"))


def resume_ticket(tenant: TenantContext, payload: dict[str, Any]) -> None:
    ticket_id = uuid.UUID(str(payload["ticket_id"]))
    snapshot = graph().get_state(_config(ticket_id))
    if not snapshot.interrupts:
        raise PermanentJobError(f"ticket {ticket_id} has no pending approval")
    result = _invoke(ticket_id, Command(resume=payload["decision"]))
    log.info("ticket.resumed", ticket_id=str(ticket_id), outcome=result.get("outcome"))


def _dead(tenant: TenantContext, payload: dict[str, Any], error: str) -> None:
    """Retries exhausted (the dead-letter queue): a human owns the ticket now."""
    _escalate(tenant, uuid.UUID(str(payload["ticket_id"])), f"processing failed: {error}")


def register_handlers() -> None:
    register(tickets.PROCESS_JOB, JobHandler(run=process_ticket, on_dead=_dead))
    register(tickets.RESUME_JOB, JobHandler(run=resume_ticket, on_dead=_dead))
