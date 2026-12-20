"""Ticket lifecycle operations. The only code that writes tickets, messages,
agent_runs and tool_calls; other modules (agents, API) go through these functions."""

from __future__ import annotations

import hashlib
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import Select, func, literal_column, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from edudesk.modules.jobs import queue as jobs
from edudesk.modules.tenants.service import TenantContext
from edudesk.modules.tickets.models import (
    AgentRun,
    Message,
    MessageRole,
    RunStatus,
    Ticket,
    TicketStatus,
    ToolCall,
    ToolCallStatus,
)

# Job kinds owned by this module; the agents module registers their handlers.
PROCESS_JOB = "ticket.process"
RESUME_JOB = "ticket.resume"

CHANNELS = ("webhook", "email", "chat", "api")


class TicketNotFoundError(LookupError):
    pass


class InvalidTransitionError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class NewTicket:
    subject: str
    body: str
    channel: str = "api"
    requester_email: str | None = None
    external_id: str | None = None
    idempotency_key: str | None = None


@dataclass(frozen=True, slots=True)
class CreateResult:
    ticket: Ticket
    created: bool


def _default_idempotency_key(t: NewTicket) -> str:
    if t.external_id:
        return f"{t.channel}:{t.external_id}"
    digest = hashlib.sha256(f"{t.requester_email}|{t.subject}|{t.body}".encode()).hexdigest()
    return f"{t.channel}:sha256:{digest[:40]}"


def create_ticket(session: Session, tenant: TenantContext, new: NewTicket) -> CreateResult:
    """Insert a ticket and its processing job in one transaction. A retried delivery
    (same idempotency key) returns the existing ticket and queues nothing."""
    key = new.idempotency_key or _default_idempotency_key(new)
    stmt = (
        insert(Ticket)
        .values(
            tenant_id=tenant.tenant_id,
            idempotency_key=key,
            external_id=new.external_id,
            channel=new.channel,
            requester_email=new.requester_email,
            subject=new.subject,
            body=new.body,
        )
        .on_conflict_do_nothing(constraint="uq_tickets_tenant_idempotency")
        .returning(Ticket.id)
    )
    ticket_id = session.execute(stmt).scalar_one_or_none()
    if ticket_id is None:
        existing = session.scalar(
            select(Ticket).where(
                Ticket.tenant_id == tenant.tenant_id, Ticket.idempotency_key == key
            )
        )
        assert existing is not None
        return CreateResult(existing, created=False)

    session.add(
        Message(
            tenant_id=tenant.tenant_id,
            ticket_id=ticket_id,
            role=MessageRole.CUSTOMER,
            content=new.body,
            author=new.requester_email,
        )
    )
    jobs.enqueue(
        session,
        tenant,
        PROCESS_JOB,
        {"ticket_id": str(ticket_id)},
        dedupe_key=f"{PROCESS_JOB}:{ticket_id}",
    )
    session.flush()
    ticket = session.get(Ticket, ticket_id)
    assert ticket is not None
    return CreateResult(ticket, created=True)


def get_ticket(session: Session, tenant: TenantContext, ticket_id: uuid.UUID) -> Ticket:
    t = session.scalar(
        select(Ticket).where(Ticket.id == ticket_id, Ticket.tenant_id == tenant.tenant_id)
    )
    if t is None:
        raise TicketNotFoundError(str(ticket_id))
    return t


@dataclass(frozen=True, slots=True)
class TicketFilter:
    status: str | None = None
    intent: str | None = None
    channel: str | None = None
    q: str | None = None
    limit: int = 50
    offset: int = 0


def _filtered(tenant: TenantContext, f: TicketFilter) -> Select[Ticket]:
    stmt = select(Ticket).where(Ticket.tenant_id == tenant.tenant_id)
    if f.status:
        stmt = stmt.where(Ticket.status == f.status)
    if f.intent:
        stmt = stmt.where(Ticket.intent == f.intent)
    if f.channel:
        stmt = stmt.where(Ticket.channel == f.channel)
    if f.q:
        like = f"%{f.q.replace('%', r'\%').replace('_', r'\_')}%"
        stmt = stmt.where(
            or_(
                Ticket.subject.ilike(like),
                Ticket.body.ilike(like),
                Ticket.requester_email.ilike(like),
            )
        )
    return stmt


def list_tickets(
    session: Session, tenant: TenantContext, f: TicketFilter
) -> tuple[list[Ticket], int]:
    base = _filtered(tenant, f)
    total = session.scalar(select(func.count()).select_from(base.subquery())) or 0
    rows = session.scalars(
        base.order_by(Ticket.created_at.desc()).limit(f.limit).offset(f.offset)
    ).all()
    return list(rows), total


def search_similar(
    session: Session, tenant: TenantContext, query: str, *, exclude: uuid.UUID | None, limit: int
) -> list[dict[str, Any]]:
    """Recent tickets sharing words with `query`: incident detection and refund follow-ups.
    Uses Postgres full-text search on the fly (ticket volume per tenant is modest)."""
    from edudesk.modules.knowledge.search import build_or_tsquery

    tsq_text = build_or_tsquery(query)
    if not tsq_text:
        return []
    doc = func.to_tsvector("english", Ticket.subject + " " + Ticket.body)
    tsq = func.to_tsquery("english", tsq_text)
    since = datetime.now(UTC) - timedelta(days=30)
    stmt = (
        select(Ticket, func.ts_rank_cd(doc, tsq).label("rank"))
        .where(Ticket.tenant_id == tenant.tenant_id, doc.op("@@")(tsq), Ticket.created_at >= since)
        .order_by(func.ts_rank_cd(doc, tsq).desc(), Ticket.created_at.desc())
        .limit(limit)
    )
    if exclude:
        stmt = stmt.where(Ticket.id != exclude)
    return [
        {
            "ticket_id": str(t.id),
            "subject": t.subject,
            "status": t.status,
            "intent": t.intent,
            "created_at": t.created_at.isoformat(),
            "relevance": round(float(rank), 4),
        }
        for t, rank in session.execute(stmt).all()
    ]


def ticket_detail(session: Session, tenant: TenantContext, ticket_id: uuid.UUID) -> dict[str, Any]:
    t = get_ticket(session, tenant, ticket_id)
    msgs = session.scalars(
        select(Message).where(Message.ticket_id == t.id).order_by(Message.created_at)
    ).all()
    runs = session.scalars(
        select(AgentRun).where(AgentRun.ticket_id == t.id).order_by(AgentRun.started_at)
    ).all()
    calls = session.scalars(
        select(ToolCall).where(ToolCall.ticket_id == t.id).order_by(ToolCall.created_at)
    ).all()
    return {
        "ticket": t,
        "messages": list(msgs),
        "agent_runs": list(runs),
        "tool_calls": list(calls),
    }


# --- writes used by the agent workflow ------------------------------------------


def set_status(
    session: Session, tenant: TenantContext, ticket_id: uuid.UUID, status: TicketStatus
) -> None:
    session.execute(
        update(Ticket)
        .where(Ticket.id == ticket_id, Ticket.tenant_id == tenant.tenant_id)
        .values(status=status)
    )


def set_triage(
    session: Session,
    tenant: TenantContext,
    ticket_id: uuid.UUID,
    *,
    intent: str,
    urgency: str,
    language: str,
    confidence: float | None = None,
) -> None:
    values: dict[str, Any] = {"intent": intent, "urgency": urgency, "language": language}
    if confidence is not None:
        values["confidence"] = confidence
    session.execute(
        update(Ticket)
        .where(Ticket.id == ticket_id, Ticket.tenant_id == tenant.tenant_id)
        .values(**values)
    )


def set_confidence(
    session: Session, tenant: TenantContext, ticket_id: uuid.UUID, confidence: float
) -> None:
    session.execute(
        update(Ticket)
        .where(Ticket.id == ticket_id, Ticket.tenant_id == tenant.tenant_id)
        .values(confidence=max(0.0, min(1.0, confidence)))
    )


def add_message(
    session: Session,
    tenant: TenantContext,
    ticket_id: uuid.UUID,
    *,
    role: MessageRole,
    content: str,
    citations: list[dict[str, Any]] | None = None,
    author: str | None = None,
) -> Message:
    m = Message(
        tenant_id=tenant.tenant_id,
        ticket_id=ticket_id,
        role=role,
        content=content,
        citations=citations or [],
        author=author,
    )
    session.add(m)
    session.flush()
    return m


def start_run(
    session: Session, tenant: TenantContext, ticket_id: uuid.UUID, agent_name: str
) -> AgentRun:
    run = AgentRun(tenant_id=tenant.tenant_id, ticket_id=ticket_id, agent_name=agent_name)
    session.add(run)
    session.flush()
    return run


def finish_run(
    session: Session,
    tenant: TenantContext,
    run_id: uuid.UUID,
    *,
    status: RunStatus,
    provider: str | None = None,
    model: str | None = None,
    input_tokens: int = 0,
    output_tokens: int = 0,
    cost_usd: Decimal = Decimal(0),
    latency_ms: int | None = None,
    steps: int = 1,
    output: dict[str, Any] | None = None,
    error: str | None = None,
    trace_id: str | None = None,
) -> None:
    run = session.get(AgentRun, run_id)
    if run is None or run.tenant_id != tenant.tenant_id:
        return
    run.status = status
    run.provider = provider
    run.model = model
    run.input_tokens = input_tokens
    run.output_tokens = output_tokens
    run.cost_usd = cost_usd
    run.latency_ms = latency_ms
    run.steps = steps
    run.output = output
    run.error = error
    run.trace_id = trace_id
    run.finished_at = datetime.now(UTC)
    if cost_usd:
        session.execute(
            update(Ticket)
            .where(Ticket.id == run.ticket_id)
            .values(total_cost_usd=Ticket.total_cost_usd + cost_usd)
        )
    session.flush()


def pending_tool_calls(
    session: Session, tenant: TenantContext, ticket_id: uuid.UUID
) -> list[ToolCall]:
    return list(
        session.scalars(
            select(ToolCall)
            .where(
                ToolCall.tenant_id == tenant.tenant_id,
                ToolCall.ticket_id == ticket_id,
                ToolCall.status == ToolCallStatus.PENDING_APPROVAL,
            )
            .order_by(ToolCall.created_at)
        )
    )


def list_approvals(session: Session, tenant: TenantContext) -> list[tuple[ToolCall, Ticket]]:
    rows = session.execute(
        select(ToolCall, Ticket)
        .join(Ticket, Ticket.id == ToolCall.ticket_id)
        .where(
            ToolCall.tenant_id == tenant.tenant_id,
            ToolCall.status == ToolCallStatus.PENDING_APPROVAL,
        )
        .order_by(ToolCall.created_at)
    ).all()
    return [(c, t) for c, t in rows]


# --- human actions ----------------------------------------------------------------


def submit_decision(
    session: Session,
    tenant: TenantContext,
    ticket_id: uuid.UUID,
    *,
    approve: bool,
    approver: str,
    note: str | None,
) -> None:
    """Record a human decision on the pending actions and queue the resume. The
    conditional UPDATE makes a double-click (or two approvers at once) a no-op."""
    claimed = session.execute(
        update(Ticket)
        .where(
            Ticket.id == ticket_id,
            Ticket.tenant_id == tenant.tenant_id,
            Ticket.status == TicketStatus.AWAITING_APPROVAL,
        )
        .values(status=TicketStatus.PROCESSING)
        .returning(Ticket.id)
    ).scalar_one_or_none()
    if claimed is None:
        get_ticket(session, tenant, ticket_id)  # raises 404 if it does not exist
        raise InvalidTransitionError("ticket is not awaiting approval")
    jobs.enqueue(
        session,
        tenant,
        RESUME_JOB,
        {
            "ticket_id": str(ticket_id),
            "decision": {"approve": approve, "approver": approver, "note": note},
        },
        dedupe_key=f"{RESUME_JOB}:{ticket_id}",
    )


def human_reply(
    session: Session,
    tenant: TenantContext,
    ticket_id: uuid.UUID,
    *,
    content: str,
    author: str,
    resolve: bool,
) -> Message:
    t = get_ticket(session, tenant, ticket_id)
    if t.status == TicketStatus.AWAITING_APPROVAL:
        raise InvalidTransitionError("decide on the pending actions first")
    msg = add_message(
        session, tenant, ticket_id, role=MessageRole.HUMAN_AGENT, content=content, author=author
    )
    if resolve:
        t.status = TicketStatus.RESOLVED
    return msg


def reprocess(session: Session, tenant: TenantContext, ticket_id: uuid.UUID) -> bool:
    t = get_ticket(session, tenant, ticket_id)
    if t.status not in (TicketStatus.ESCALATED, TicketStatus.FAILED, TicketStatus.NEEDS_REVIEW):
        raise InvalidTransitionError(f"cannot reprocess a {t.status} ticket")
    t.status = TicketStatus.RECEIVED
    job = jobs.enqueue(
        session,
        tenant,
        PROCESS_JOB,
        {"ticket_id": str(ticket_id), "restart": True},
        dedupe_key=f"{PROCESS_JOB}:{ticket_id}",
    )
    return job is not None


# --- reporting --------------------------------------------------------------------


def stats(session: Session, tenant: TenantContext, *, days: int = 14) -> dict[str, Any]:
    tid = tenant.tenant_id
    by_status = dict(
        session.execute(
            select(Ticket.status, func.count())
            .where(Ticket.tenant_id == tid)
            .group_by(Ticket.status)
        ).all()
    )
    intent_label = func.coalesce(Ticket.intent, literal_column("'unclassified'")).label("intent")
    by_intent = dict(
        session.execute(
            select(intent_label, func.count()).where(Ticket.tenant_id == tid).group_by(intent_label)
        ).all()
    )
    by_channel = dict(
        session.execute(
            select(Ticket.channel, func.count())
            .where(Ticket.tenant_id == tid)
            .group_by(Ticket.channel)
        ).all()
    )
    total = sum(by_status.values())
    cost = session.scalar(
        select(func.coalesce(func.sum(Ticket.total_cost_usd), 0)).where(Ticket.tenant_id == tid)
    )
    run_stats = session.execute(
        select(
            AgentRun.agent_name,
            func.count(),
            func.avg(AgentRun.latency_ms),
            func.sum(AgentRun.cost_usd),
            func.sum(AgentRun.input_tokens + AgentRun.output_tokens),
        )
        .where(AgentRun.tenant_id == tid)
        .group_by(AgentRun.agent_name)
        .order_by(AgentRun.agent_name)
    ).all()
    since = datetime.now(UTC) - timedelta(days=days)
    day = func.date_trunc("day", Ticket.created_at)
    volume = session.execute(
        select(day, func.count())
        .where(Ticket.tenant_id == tid, Ticket.created_at >= since)
        .group_by(day)
        .order_by(day)
    ).all()
    had_human = select(Message.ticket_id).where(
        Message.tenant_id == tid, Message.role == MessageRole.HUMAN_AGENT
    )
    automated = session.scalar(
        select(func.count()).where(
            Ticket.tenant_id == tid,
            Ticket.status == TicketStatus.RESOLVED,
            Ticket.id.not_in(had_human),
        )
    )
    return {
        "total_tickets": total,
        "by_status": by_status,
        "by_intent": by_intent,
        "by_channel": by_channel,
        "pending_approvals": session.scalar(
            select(func.count()).where(
                ToolCall.tenant_id == tid, ToolCall.status == ToolCallStatus.PENDING_APPROVAL
            )
        ),
        "resolved_without_human": automated or 0,
        "total_cost_usd": float(cost or 0),
        "avg_cost_per_ticket_usd": float(cost or 0) / total if total else 0.0,
        "agents": [
            {
                "agent": name,
                "runs": n,
                "avg_latency_ms": round(float(lat), 1) if lat is not None else None,
                "cost_usd": float(c or 0),
                "tokens": int(tok or 0),
            }
            for name, n, lat, c, tok in run_stats
        ],
        "daily_volume": [{"day": d.date().isoformat(), "tickets": n} for d, n in volume],
        "jobs": jobs.counts(session, tenant),
    }
