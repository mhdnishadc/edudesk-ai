"""Tool registry and execution with an audit trail.

Every call, read-only or not, becomes a tool_calls row. Side-effecting tools are
never executed directly: the agent can only *propose* them (status
pending_approval); a human decision moves them to approved, and only then do they
run. The idempotency key makes a retried job re-use the stored result instead of
refunding twice.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from edudesk.modules.tenants.service import TenantContext
from edudesk.modules.tickets.models import ToolCall, ToolCallStatus


@dataclass(frozen=True, slots=True)
class ToolContext:
    """What a tool may know about the caller. tenant comes from credentials; the
    requester email from the ticket record, never from model output."""

    tenant: TenantContext
    ticket_id: uuid.UUID | None = None
    requester_email: str | None = None
    actor: str = "agent"


Handler = Callable[[Session, ToolContext, Any], dict[str, Any]]


@dataclass(frozen=True, slots=True)
class ToolSpec:
    name: str
    description: str
    args_model: type[BaseModel]
    handler: Handler
    side_effecting: bool = False

    def json_schema(self) -> dict[str, Any]:
        return self.args_model.model_json_schema()


class ToolError(RuntimeError):
    pass


class UnknownToolError(ToolError):
    pass


class ToolArgumentError(ToolError):
    pass


class ApprovalRequiredError(ToolError):
    pass


_REGISTRY: dict[str, ToolSpec] = {}


def register(spec: ToolSpec) -> ToolSpec:
    _REGISTRY[spec.name] = spec
    return spec


def get_tool(name: str) -> ToolSpec:
    try:
        return _REGISTRY[name]
    except KeyError:
        raise UnknownToolError(name) from None


def all_tools() -> list[ToolSpec]:
    return sorted(_REGISTRY.values(), key=lambda t: t.name)


def validate_args(name: str, args: dict[str, Any]) -> BaseModel:
    spec = get_tool(name)
    try:
        return spec.args_model.model_validate(args)
    except ValidationError as exc:
        raise ToolArgumentError(f"{name}: {exc.errors(include_url=False)}") from exc


def idempotency_key(ticket_id: uuid.UUID | None, name: str, args: dict[str, Any]) -> str:
    """Same ticket + tool + arguments => same key. Ad-hoc calls (MCP, no ticket) are
    never de-duplicated: a repeated read must see fresh data."""
    if ticket_id is None:
        return f"{name}:adhoc:{uuid.uuid4().hex}"
    canonical = json.dumps(args, sort_keys=True, separators=(",", ":"), default=str)
    digest = hashlib.sha256(f"{ticket_id}|{name}|{canonical}".encode()).hexdigest()
    return f"{name}:{digest[:48]}"


def _existing(session: Session, tenant: TenantContext, key: str) -> ToolCall | None:
    return session.scalar(
        select(ToolCall).where(
            ToolCall.tenant_id == tenant.tenant_id, ToolCall.idempotency_key == key
        )
    )


def _run(spec: ToolSpec, session: Session, ctx: ToolContext, args: BaseModel) -> dict[str, Any]:
    # A savepoint, so a failing write tool leaves no partial changes behind
    # while the audit row recording the failure still commits.
    with session.begin_nested():
        return spec.handler(session, ctx, args)


def execute_read_only(
    session: Session,
    ctx: ToolContext,
    name: str,
    args: dict[str, Any],
    *,
    agent_run_id: uuid.UUID | None = None,
) -> ToolCall:
    """Run a read-only tool now and audit it. Errors are recorded, not raised: the
    agent sees `{"error": ...}` as the result and can work with that."""
    spec = get_tool(name)
    if spec.side_effecting:
        raise ApprovalRequiredError(f"{name} changes data and needs approval")
    parsed = validate_args(name, args)
    clean = parsed.model_dump(mode="json", exclude_none=True)
    key = idempotency_key(ctx.ticket_id, name, clean)
    if (prior := _existing(session, ctx.tenant, key)) is not None:
        return prior
    call = ToolCall(
        tenant_id=ctx.tenant.tenant_id,
        ticket_id=ctx.ticket_id,
        agent_run_id=agent_run_id,
        tool_name=name,
        arguments=clean,
        side_effecting=False,
        idempotency_key=key,
        status=ToolCallStatus.EXECUTED,
    )
    try:
        call.result = _run(spec, session, ctx, parsed)
    except (LookupError, ValueError) as exc:
        call.status = ToolCallStatus.FAILED
        call.error = str(exc)
        call.result = {"error": str(exc)}
    session.add(call)
    session.flush()
    return call


def propose(
    session: Session,
    ctx: ToolContext,
    name: str,
    args: dict[str, Any],
    *,
    agent_run_id: uuid.UUID | None = None,
    rationale: str | None = None,
) -> ToolCall:
    """Record a side-effecting call as pending human approval. Nothing runs."""
    spec = get_tool(name)
    if not spec.side_effecting:
        raise ToolError(f"{name} is read-only; execute it directly")
    parsed = validate_args(name, args)
    clean = parsed.model_dump(mode="json", exclude_none=True)
    key = idempotency_key(ctx.ticket_id, name, clean)
    if (prior := _existing(session, ctx.tenant, key)) is not None:
        return prior
    call = ToolCall(
        tenant_id=ctx.tenant.tenant_id,
        ticket_id=ctx.ticket_id,
        agent_run_id=agent_run_id,
        tool_name=name,
        arguments=clean,
        side_effecting=True,
        idempotency_key=key,
        status=ToolCallStatus.PENDING_APPROVAL,
        result={"rationale": rationale} if rationale else None,
    )
    session.add(call)
    session.flush()
    return call


def decide(
    session: Session, ctx: ToolContext, call: ToolCall, *, approve: bool, approver: str
) -> ToolCall:
    """Apply a human decision to a pending call; on approval, execute it once."""
    if call.tenant_id != ctx.tenant.tenant_id:
        raise ToolError("tool call belongs to another tenant")
    if call.status != ToolCallStatus.PENDING_APPROVAL:
        return call  # already decided (retried job): idempotent
    call.approved_by = approver
    call.approved_at = datetime.now(UTC)
    if not approve:
        call.status = ToolCallStatus.REJECTED
        session.flush()
        return call
    call.status = ToolCallStatus.APPROVED
    spec = get_tool(call.tool_name)
    parsed = validate_args(call.tool_name, call.arguments)
    try:
        result = _run(spec, session, replace(ctx, actor=approver), parsed)
        call.result = {**(call.result or {}), **result}
        call.status = ToolCallStatus.EXECUTED
    except (LookupError, ValueError) as exc:
        call.status = ToolCallStatus.FAILED
        call.error = str(exc)
    session.flush()
    return call
