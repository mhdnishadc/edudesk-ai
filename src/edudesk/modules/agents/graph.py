"""The ticket workflow as a LangGraph state machine.

    triage -> retrieve -> plan_and_lookup -> draft --+--> respond                (confident)
                                                     +--> handoff                (needs a human)
                                                     +--> request_approval -> await_decision
                                                                                 |
                                                     respond <-- approved -------+
                                                     handoff <-- rejected -------+

State holds only JSON-safe values: it is checkpointed to Postgres after every node
(thread_id = ticket_id), so a crashed worker resumes from the last finished node,
and `await_decision` can wait days for a human without holding any process.

Nodes do their own short DB transactions; LLM calls happen outside any transaction.
"""

from __future__ import annotations

import uuid
from typing import Any, Literal, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from edudesk.core.config import get_settings
from edudesk.core.db import session_scope
from edudesk.core.logging import get_logger
from edudesk.modules.agents import guardrails, prompts
from edudesk.modules.agents.schemas import DraftReply, RerankResult, RouterDecision, ToolPlan
from edudesk.modules.knowledge.api import get_embedder
from edudesk.modules.knowledge.search import hybrid_search
from edudesk.modules.llm.base import LLMResult, Tier
from edudesk.modules.llm.client import get_llm
from edudesk.modules.notifications.service import notify_slack, send_email
from edudesk.modules.observability.tracing import get_tracer
from edudesk.modules.tenants.service import TenantContext
from edudesk.modules.tickets import service as tickets
from edudesk.modules.tickets.models import MessageRole, RunStatus, TicketStatus, ToolCallStatus
from edudesk.modules.tools import registry as tools
from edudesk.modules.tools.catalog import READ_ONLY_TOOLS

log = get_logger(__name__)


class TicketState(TypedDict, total=False):
    tenant_id: str
    ticket_id: str
    trace_id: str
    subject: str
    body: str
    requester_email: str | None
    injection: list[str]
    route: dict[str, Any]
    hits: list[dict[str, Any]]
    reads: list[dict[str, Any]]
    draft: dict[str, Any]
    pending: list[str]  # ids of tool calls awaiting approval
    executed: list[dict[str, Any]]
    review_reason: str | None
    outcome: str
    steps: int
    cost_usd: float


# --- helpers -----------------------------------------------------------------------


def _tenant(state: TicketState) -> TenantContext:
    return TenantContext(tenant_id=uuid.UUID(state["tenant_id"]), slug="")


def _tid(state: TicketState) -> uuid.UUID:
    return uuid.UUID(state["ticket_id"])


def _budget(state: TicketState) -> None:
    s = get_settings()
    guardrails.check_budget(
        steps=state.get("steps", 0) + 1,
        cost_usd=state.get("cost_usd", 0.0),
        max_steps=s.max_agent_steps,
        max_cost=s.max_ticket_cost_usd,
    )


def _record(
    state: TicketState,
    agent: str,
    result: LLMResult[Any] | None,
    *,
    output: dict[str, Any] | None = None,
    error: str | None = None,
) -> dict[str, Any]:
    """Write one agent_runs row and return the state increments for steps/cost."""
    tenant, tid = _tenant(state), _tid(state)
    with session_scope() as s:
        run = tickets.start_run(s, tenant, tid, agent)
        tickets.finish_run(
            s,
            tenant,
            run.id,
            status=RunStatus.FAILED if error else RunStatus.SUCCEEDED,
            provider=result.provider if result else None,
            model=result.model if result else None,
            input_tokens=result.usage.input_tokens if result else 0,
            output_tokens=result.usage.output_tokens if result else 0,
            cost_usd=result.cost_usd if result else 0,  # type: ignore[arg-type]
            latency_ms=result.latency_ms if result else None,
            output=output
            if output is not None
            else (result.output.model_dump(mode="json") if result else None),
            error=error,
            trace_id=state.get("trace_id"),
        )
    cost = float(result.cost_usd) if result else 0.0
    return {"steps": state.get("steps", 0) + 1, "cost_usd": state.get("cost_usd", 0.0) + cost}


# --- nodes -------------------------------------------------------------------------


def triage(state: TicketState) -> dict[str, Any]:
    _budget(state)
    text = f"{state['subject']}\n{state['body']}"
    injection = guardrails.detect_injection(text)
    with session_scope() as s:
        tickets.set_status(s, _tenant(state), _tid(state), TicketStatus.PROCESSING)
    result = get_llm().generate(
        Tier.ROUTER,
        name="router",
        system=prompts.ROUTER_SYSTEM,
        user=prompts.ticket_block(state["subject"], state["body"]),
        schema=RouterDecision,
        context={"subject": state["subject"], "body": state["body"]},
        trace_id=state.get("trace_id"),
    )
    d = result.output
    flagged = injection or (["router flagged injection"] if d.injection_suspected else [])
    with session_scope() as s:
        tickets.set_triage(
            s,
            _tenant(state),
            _tid(state),
            intent=d.intent,
            urgency=d.urgency,
            language=d.language if d.language != "other" else "und",
            confidence=guardrails.clamp01(d.confidence),
        )
    return {
        "route": d.model_dump(mode="json"),
        "injection": flagged,
        **_record(state, "router", result),
    }


def retrieve(state: TicketState) -> dict[str, Any]:
    s_ = get_settings()
    query = f"{state['subject']}\n{state['body']}"
    with session_scope() as s:
        hits = hybrid_search(
            s,
            _tenant(state),
            query,
            embedder=get_embedder(),
            top_k=s_.search_top_k * (2 if s_.llm_rerank else 1),
            candidate_k=s_.search_candidate_k,
            rrf_k=s_.rrf_k,
        )
    out: list[dict[str, Any]] = [
        {
            "source_uri": h.source_uri,
            "title": h.title,
            "heading": h.heading,
            "content": h.content,
            "score": h.score,
            "vector_rank": h.vector_rank,
            "fts_rank": h.fts_rank,
        }
        for h in hits
    ]
    increments: dict[str, Any] = {}
    if s_.llm_rerank and len(out) > 1:
        _budget(state)
        numbered = "\n\n".join(f"[{i}] {h['content'][:600]}" for i, h in enumerate(out))
        result = get_llm().generate(
            Tier.ROUTER,
            name="reranker",
            system=prompts.RERANK_SYSTEM,
            user=f"{prompts.ticket_block(state['subject'], state['body'])}\n\n{numbered}",
            schema=RerankResult,
            context={"hits": out},
            trace_id=state.get("trace_id"),
        )
        order = [i for i in dict.fromkeys(result.output.order) if 0 <= i < len(out)]
        order += [i for i in range(len(out)) if i not in order]
        out = [out[i] for i in order]
        increments = _record(state, "reranker", result)
    get_tracer().span(
        trace_id=state.get("trace_id"),
        name="retrieve",
        input={"query": query[:500]},
        output=[h["source_uri"] for h in out],
    )
    return {"hits": out[: s_.search_top_k], **increments}


def plan_and_lookup(state: TicketState) -> dict[str, Any]:
    intent = state["route"]["intent"]
    allowed = guardrails.ALLOWED_TOOLS[intent] & READ_ONLY_TOOLS
    if not allowed:
        return {"reads": []}
    _budget(state)
    tool_doc = "\n".join(
        f"- {t.name}: {t.description}" for t in tools.all_tools() if t.name in allowed
    )
    result = get_llm().generate(
        Tier.ANSWER,
        name=f"planner:{intent}",
        system=prompts.PLANNER_SYSTEM.format(intent=intent, tools=tool_doc),
        user=prompts.ticket_block(state["subject"], state["body"]),
        schema=ToolPlan,
        context={
            "intent": intent,
            "subject": state["subject"],
            "body": state["body"],
            "injection": bool(state.get("injection")),
        },
        trace_id=state.get("trace_id"),
    )
    planned, rejected = guardrails.ground_reads(
        result.output.reads,
        intent=intent,
        ticket_text=f"{state['subject']}\n{state['body']}",
        has_requester_email=bool(state.get("requester_email")),
    )
    increments = _record(
        state,
        f"planner:{intent}",
        result,
        output=result.output.model_dump(mode="json")
        | {"rejected": [{"tool": r.item, "reason": r.reason} for r in rejected]},
    )
    ctx = tools.ToolContext(
        tenant=_tenant(state), ticket_id=_tid(state), requester_email=state.get("requester_email")
    )
    reads: list[dict[str, Any]] = []
    with session_scope() as s:
        for p in planned:
            args = guardrails.read_args(p)
            try:
                call = tools.execute_read_only(s, ctx, p.tool, args)
            except tools.ToolError as exc:
                log.warning("tool.rejected", tool=p.tool, error=str(exc))
                continue
            reads.append({"tool": p.tool, "arguments": call.arguments, "result": call.result or {}})
            get_tracer().span(
                trace_id=state.get("trace_id"),
                name=f"tool:{p.tool}",
                input=call.arguments,
                output=call.result,
                level="ERROR" if call.status == ToolCallStatus.FAILED else "DEFAULT",
            )
    return {"reads": reads, **increments}


def draft(state: TicketState) -> dict[str, Any]:
    _budget(state)
    s_ = get_settings()
    intent = state["route"]["intent"]
    language = state["route"]["language"]
    user = "\n\n".join(
        [
            prompts.ticket_block(state["subject"], state["body"]),
            prompts.kb_block(state.get("hits", [])),
            prompts.records_block(state.get("reads", [])),
        ]
    )
    result = get_llm().generate(
        Tier.ANSWER,
        name=f"drafter:{intent}",
        system=prompts.DRAFTER_SYSTEM.format(intent=intent, language=language),
        user=user,
        schema=DraftReply,
        context={
            "intent": intent,
            "language": language,
            "subject": state["subject"],
            "body": state["body"],
            "hits": state.get("hits", []),
            "reads": state.get("reads", []),
            "injection": bool(state.get("injection")),
        },
        trace_id=state.get("trace_id"),
    )
    d: DraftReply = result.output
    injection = bool(state.get("injection"))
    actions, rejected = guardrails.ground_actions(
        d.proposed_actions,
        intent=intent,
        reads=state.get("reads", []),
        injection=injection,
        max_refund=s_.max_refund_amount,
    )
    known = {h["source_uri"] for h in state.get("hits", [])}
    citations = [
        {"source_uri": h["source_uri"], "heading": h["heading"], "title": h["title"]}
        for h in state.get("hits", [])
        if h["source_uri"] in set(d.cited_sources) & known
    ]
    reply = guardrails.redact(d.reply.strip(), allow_email=state.get("requester_email"))
    confidence = guardrails.clamp01(d.confidence)

    reasons: list[str] = []
    if injection:
        reasons.append("possible prompt injection: " + "; ".join(state["injection"])[:200])
    if d.needs_human:
        reasons.append(d.needs_human_reason or "model asked for a human")
    if confidence < s_.confidence_threshold:
        reasons.append(f"confidence {confidence:.2f} below {s_.confidence_threshold}")
    if rejected:
        reasons.append("rejected actions: " + "; ".join(f"{r.item}: {r.reason}" for r in rejected))
    if not reply:
        reasons.append("empty reply")

    increments = _record(
        state,
        f"drafter:{intent}",
        result,
        output=d.model_dump(mode="json")
        | {"rejected_actions": [{"tool": r.item, "reason": r.reason} for r in rejected]},
    )
    pending: list[str] = []
    if actions and not reasons:
        ctx = tools.ToolContext(
            tenant=_tenant(state),
            ticket_id=_tid(state),
            requester_email=state.get("requester_email"),
        )
        with session_scope() as s:
            for a in actions:
                call = tools.propose(
                    s, ctx, a["tool"], a["arguments"], rationale=a["arguments"]["reason"]
                )
                pending.append(str(call.id))
    with session_scope() as s:
        tickets.set_confidence(s, _tenant(state), _tid(state), confidence)
    return {
        "draft": {"reply": reply, "citations": citations, "confidence": confidence},
        "pending": pending,
        "review_reason": "; ".join(reasons) or None,
        **increments,
    }


def after_draft(state: TicketState) -> Literal["request_approval", "handoff", "respond"]:
    if state.get("review_reason"):
        return "handoff"
    if state.get("pending"):
        return "request_approval"
    return "respond"


def request_approval(state: TicketState) -> dict[str, Any]:
    tenant, tid = _tenant(state), _tid(state)
    with session_scope() as s:
        calls = tickets.pending_tool_calls(s, tenant, tid)
        tickets.set_status(s, tenant, tid, TicketStatus.AWAITING_APPROVAL)
        summary = [
            f"{c.tool_name}({', '.join(f'{k}={v}' for k, v in c.arguments.items())})" for c in calls
        ]
        tickets.add_message(
            s,
            tenant,
            tid,
            role=MessageRole.SYSTEM,
            content="Waiting for approval of: " + "; ".join(summary),
        )
    url = f"{get_settings().app_base_url}/tickets/{tid}"
    notify_slack(
        f":warning: *Approval needed* for ticket _{state['subject'][:120]}_",
        fields={"Actions": "\n".join(summary)[:1900], "Urgency": state["route"]["urgency"]},
        url=url,
    )
    return {"outcome": "awaiting_approval"}


def await_decision(state: TicketState) -> dict[str, Any]:
    # Pauses the graph here; the run ends and the checkpoint waits in Postgres.
    # `resume_ticket` continues it with Command(resume=decision).
    decision: dict[str, Any] = interrupt(
        {"ticket_id": state["ticket_id"], "pending": state["pending"]}
    )
    approve = bool(decision.get("approve"))
    approver = str(decision.get("approver") or "unknown")
    tenant, tid = _tenant(state), _tid(state)
    ctx = tools.ToolContext(
        tenant=tenant, ticket_id=tid, requester_email=state.get("requester_email")
    )
    executed: list[dict[str, Any]] = []
    with session_scope() as s:
        for call in tickets.pending_tool_calls(s, tenant, tid):
            done = tools.decide(s, ctx, call, approve=approve, approver=approver)
            executed.append(
                {
                    "tool": done.tool_name,
                    "status": done.status,
                    "result": done.result,
                    "error": done.error,
                }
            )
        note = decision.get("note")
        tickets.add_message(
            s,
            tenant,
            tid,
            role=MessageRole.SYSTEM,
            content=f"{'Approved' if approve else 'Rejected'} by {approver}"
            + (f": {note}" if note else ""),
            author=approver,
        )
    failed = [e for e in executed if e["status"] == ToolCallStatus.FAILED]
    reason = None
    if not approve:
        reason = f"actions rejected by {approver}"
    elif failed:
        reason = "approved action failed: " + "; ".join(
            f"{e['tool']}: {e['error']}" for e in failed
        )
    return {"executed": executed, "review_reason": reason}


def after_decision(state: TicketState) -> Literal["respond", "handoff"]:
    return "handoff" if state.get("review_reason") else "respond"


def respond(state: TicketState) -> dict[str, Any]:
    tenant, tid = _tenant(state), _tid(state)
    reply = state["draft"]["reply"]
    done = [e for e in state.get("executed", []) if e["status"] == ToolCallStatus.EXECUTED]
    if done:
        refs = [
            str(e["result"].get("refund_reference") or e["result"].get("invoice_no") or "")
            for e in done
            if e.get("result")
        ]
        reply += "\n\nUpdate: the approved correction has been processed" + (
            f" (reference {', '.join(r for r in refs if r)})." if any(refs) else "."
        )
    with session_scope() as s:
        t = tickets.get_ticket(s, tenant, tid)
        if t.status == TicketStatus.RESOLVED:  # node re-run after a crash: already sent
            return {"outcome": "resolved"}
        tickets.add_message(
            s,
            tenant,
            tid,
            role=MessageRole.AGENT,
            content=reply,
            citations=state["draft"]["citations"],
        )
        tickets.set_status(s, tenant, tid, TicketStatus.RESOLVED)
        to = t.requester_email
    if to:
        send_email(to, f"Re: {state['subject']}", reply)
    if state.get("route", {}).get("urgency") == "critical":
        # Answered, but a critical ticket (outage, exam day) always pages a human too.
        notify_slack(
            f":rotating_light: *Critical ticket* (auto-answered): _{state['subject'][:120]}_",
            fields={"Summary": state["route"].get("summary", "")[:500]},
            url=f"{get_settings().app_base_url}/tickets/{tid}",
        )
    return {"outcome": "resolved"}


def handoff(state: TicketState) -> dict[str, Any]:
    tenant, tid = _tenant(state), _tid(state)
    reason = state.get("review_reason") or "needs review"
    with session_scope() as s:
        if state.get("draft", {}).get("reply"):
            tickets.add_message(
                s,
                tenant,
                tid,
                role=MessageRole.SYSTEM,
                content="Suggested reply (not sent):\n\n" + state["draft"]["reply"],
                citations=state["draft"]["citations"],
            )
        tickets.add_message(
            s, tenant, tid, role=MessageRole.SYSTEM, content=f"Handed to a human: {reason}"
        )
        tickets.set_status(s, tenant, tid, TicketStatus.NEEDS_REVIEW)
    notify_slack(
        f":raising_hand: *Needs review*: _{state['subject'][:120]}_",
        fields={"Reason": reason[:500], "Urgency": state.get("route", {}).get("urgency", "?")},
        url=f"{get_settings().app_base_url}/tickets/{tid}",
    )
    return {"outcome": "needs_review"}


def build_graph() -> StateGraph[TicketState]:
    g: StateGraph[TicketState] = StateGraph(TicketState)
    g.add_node("triage", triage)
    g.add_node("retrieve", retrieve)
    g.add_node("plan_and_lookup", plan_and_lookup)
    g.add_node("draft", draft)
    g.add_node("request_approval", request_approval)
    g.add_node("await_decision", await_decision)
    g.add_node("respond", respond)
    g.add_node("handoff", handoff)
    g.add_edge(START, "triage")
    g.add_edge("triage", "retrieve")
    g.add_edge("retrieve", "plan_and_lookup")
    g.add_edge("plan_and_lookup", "draft")
    g.add_conditional_edges("draft", after_draft)
    g.add_edge("request_approval", "await_decision")
    g.add_conditional_edges("await_decision", after_decision)
    g.add_edge("respond", END)
    g.add_edge("handoff", END)
    return g
