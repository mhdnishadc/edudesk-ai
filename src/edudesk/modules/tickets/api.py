"""HTTP surface of the tickets module: intake (API, chat, webhooks, email), the
operator console endpoints, approvals and reporting."""

from __future__ import annotations

import json
import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response, status
from pydantic import ValidationError
from sqlalchemy.orm import Session

from edudesk.core.db import get_db
from edudesk.core.security import SignatureError, verify_signature
from edudesk.modules.jobs import queue as jobs
from edudesk.modules.tenants import service as tenants
from edudesk.modules.tenants.deps import CurrentTenant
from edudesk.modules.tenants.service import TenantContext
from edudesk.modules.tickets import service
from edudesk.modules.tickets.schemas import (
    AgentRunOut,
    ApprovalOut,
    DecisionIn,
    InboundEmailIn,
    MessageOut,
    ReplyIn,
    TicketCreated,
    TicketDetail,
    TicketIn,
    TicketOut,
    TicketPage,
    ToolCallOut,
    WebhookTicketIn,
)

router = APIRouter(prefix="/v1", tags=["tickets"])
webhooks = APIRouter(prefix="/webhooks", tags=["webhooks"])

Operator = Annotated[str | None, Header(alias="X-Operator", max_length=200)]


def _operator(tenant: TenantContext, operator: str | None) -> str:
    """Who is acting, for the audit trail. The console sends the signed-in operator."""
    return (operator or "").strip() or f"api-key:{tenant.slug}"


def _not_found(exc: Exception) -> HTTPException:
    return HTTPException(status.HTTP_404_NOT_FOUND, "ticket not found")


def _created(result: service.CreateResult, response: Response) -> TicketCreated:
    response.status_code = status.HTTP_201_CREATED if result.created else status.HTTP_200_OK
    return TicketCreated(ticket=TicketOut.model_validate(result.ticket), created=result.created)


@router.get("/me", tags=["tenants"])
def me(tenant: CurrentTenant, db: Session = Depends(get_db)) -> dict[str, Any]:
    t = tenants.get_by_slug(db, tenant.slug)
    return {"tenant_id": str(tenant.tenant_id), "slug": tenant.slug, "name": t.name if t else None}


@router.post("/tickets", response_model=TicketCreated, status_code=status.HTTP_201_CREATED)
def create_ticket(
    payload: TicketIn,
    tenant: CurrentTenant,
    response: Response,
    db: Session = Depends(get_db),
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key", max_length=128)] = None,
) -> TicketCreated:
    result = service.create_ticket(
        db,
        tenant,
        service.NewTicket(
            subject=payload.subject,
            body=payload.body,
            channel=payload.channel,
            requester_email=payload.requester_email,
            external_id=payload.external_id,
            idempotency_key=f"key:{idempotency_key}" if idempotency_key else None,
        ),
    )
    return _created(result, response)


@router.get("/tickets", response_model=TicketPage)
def list_tickets(
    tenant: CurrentTenant,
    db: Session = Depends(get_db),
    status_: Annotated[str | None, Query(alias="status")] = None,
    intent: str | None = None,
    channel: str | None = None,
    q: Annotated[str | None, Query(max_length=200)] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> TicketPage:
    items, total = service.list_tickets(
        db,
        tenant,
        service.TicketFilter(
            status=status_, intent=intent, channel=channel, q=q, limit=limit, offset=offset
        ),
    )
    return TicketPage(
        items=[TicketOut.model_validate(t) for t in items], total=total, limit=limit, offset=offset
    )


@router.get("/tickets/{ticket_id}", response_model=TicketDetail)
def get_ticket(
    ticket_id: uuid.UUID, tenant: CurrentTenant, db: Session = Depends(get_db)
) -> TicketDetail:
    try:
        d = service.ticket_detail(db, tenant, ticket_id)
    except service.TicketNotFoundError as exc:
        raise _not_found(exc) from exc
    return TicketDetail(
        ticket=TicketOut.model_validate(d["ticket"]),
        messages=[MessageOut.model_validate(m) for m in d["messages"]],
        agent_runs=[AgentRunOut.model_validate(r) for r in d["agent_runs"]],
        tool_calls=[ToolCallOut.model_validate(c) for c in d["tool_calls"]],
    )


@router.post("/tickets/{ticket_id}/decision", status_code=status.HTTP_202_ACCEPTED)
def decide(
    ticket_id: uuid.UUID,
    payload: DecisionIn,
    tenant: CurrentTenant,
    operator: Operator = None,
    db: Session = Depends(get_db),
) -> dict[str, str]:
    """Approve or reject the actions the agent proposed. The workflow resumes in the
    background worker; poll the ticket for the outcome."""
    try:
        service.submit_decision(
            db,
            tenant,
            ticket_id,
            approve=payload.approve,
            approver=_operator(tenant, operator),
            note=payload.note,
        )
    except service.TicketNotFoundError as exc:
        raise _not_found(exc) from exc
    except service.InvalidTransitionError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    return {"status": "queued"}


@router.post("/tickets/{ticket_id}/reply", response_model=MessageOut, status_code=201)
def reply(
    ticket_id: uuid.UUID,
    payload: ReplyIn,
    tenant: CurrentTenant,
    operator: Operator = None,
    db: Session = Depends(get_db),
) -> MessageOut:
    try:
        msg = service.human_reply(
            db,
            tenant,
            ticket_id,
            content=payload.content,
            author=_operator(tenant, operator),
            resolve=payload.resolve,
        )
    except service.TicketNotFoundError as exc:
        raise _not_found(exc) from exc
    except service.InvalidTransitionError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    return MessageOut.model_validate(msg)


@router.post("/tickets/{ticket_id}/reprocess", status_code=status.HTTP_202_ACCEPTED)
def reprocess(
    ticket_id: uuid.UUID, tenant: CurrentTenant, db: Session = Depends(get_db)
) -> dict[str, str]:
    try:
        queued = service.reprocess(db, tenant, ticket_id)
    except service.TicketNotFoundError as exc:
        raise _not_found(exc) from exc
    except service.InvalidTransitionError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    return {"status": "queued" if queued else "already_queued"}


@router.get("/approvals", response_model=list[ApprovalOut])
def approvals(tenant: CurrentTenant, db: Session = Depends(get_db)) -> list[ApprovalOut]:
    return [
        ApprovalOut(tool_call=ToolCallOut.model_validate(c), ticket=TicketOut.model_validate(t))
        for c, t in service.list_approvals(db, tenant)
    ]


@router.get("/stats")
def stats(
    tenant: CurrentTenant,
    db: Session = Depends(get_db),
    days: Annotated[int, Query(ge=1, le=90)] = 14,
) -> dict[str, Any]:
    return service.stats(db, tenant, days=days)


@router.post("/jobs/{job_id}/retry", tags=["ops"], status_code=status.HTTP_202_ACCEPTED)
def retry_job(
    job_id: uuid.UUID, tenant: CurrentTenant, db: Session = Depends(get_db)
) -> dict[str, str]:
    """Re-queue a dead-lettered job."""
    if not jobs.retry_dead(db, tenant, job_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no dead job with that id")
    return {"status": "queued"}


# --- webhooks: authenticated by HMAC signature, not API key ------------------------


async def _raw_body(request: Request) -> bytes:
    """The exact bytes that were signed (re-serialised JSON would not verify)."""
    return await request.body()


def _verified(
    body: bytes, db: Session, tenant_slug: str | None, signature: str | None, timestamp: str | None
) -> tuple[TenantContext, dict[str, Any]]:
    tenant = tenants.get_by_slug(db, tenant_slug) if tenant_slug else None
    if tenant is None or not tenant.is_active:
        # Same answer as a bad signature: do not reveal which tenants exist.
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid signature")
    try:
        verify_signature(tenant.webhook_secret, body, signature, timestamp)
        data = json.loads(body)
    except SignatureError as exc:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid signature") from exc
    except ValueError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "body is not JSON") from exc
    return TenantContext(tenant_id=tenant.id, slug=tenant.slug), data


SigHeaders = tuple[str | None, str | None, str | None]


def _sig_headers(
    x_edudesk_tenant: Annotated[str | None, Header()] = None,
    x_edudesk_signature: Annotated[str | None, Header()] = None,
    x_edudesk_timestamp: Annotated[str | None, Header()] = None,
) -> SigHeaders:
    return x_edudesk_tenant, x_edudesk_signature, x_edudesk_timestamp


@webhooks.post("/ticket", response_model=TicketCreated, status_code=status.HTTP_202_ACCEPTED)
def ticket_webhook(
    response: Response,
    body: bytes = Depends(_raw_body),
    headers: SigHeaders = Depends(_sig_headers),
    db: Session = Depends(get_db),
) -> TicketCreated:
    """Signed delivery from a helpdesk or CRM. Returns 202 at once; a worker triages.
    Redeliveries with the same external_id return the original ticket (200)."""
    tenant, data = _verified(body, db, *headers)
    try:
        payload = WebhookTicketIn.model_validate(data)
    except ValidationError as exc:
        raise HTTPException(422, exc.errors(include_url=False)) from exc
    result = service.create_ticket(
        db,
        tenant,
        service.NewTicket(
            subject=payload.subject,
            body=payload.body,
            channel="webhook",
            requester_email=payload.requester_email,
            external_id=payload.external_id,
        ),
    )
    out = _created(result, response)
    response.status_code = status.HTTP_202_ACCEPTED if result.created else status.HTTP_200_OK
    return out


@webhooks.post("/email", response_model=TicketCreated, status_code=status.HTTP_202_ACCEPTED)
def email_webhook(
    response: Response,
    body: bytes = Depends(_raw_body),
    headers: SigHeaders = Depends(_sig_headers),
    db: Session = Depends(get_db),
) -> TicketCreated:
    """Inbound support email (parsed by the email provider). Message-ID de-duplicates."""
    tenant, data = _verified(body, db, *headers)
    try:
        payload = InboundEmailIn.model_validate(data)
    except ValidationError as exc:
        raise HTTPException(422, exc.errors(include_url=False)) from exc
    result = service.create_ticket(
        db,
        tenant,
        service.NewTicket(
            subject=payload.subject,
            body=payload.text,
            channel="email",
            requester_email=payload.from_,
            external_id=payload.message_id,
        ),
    )
    out = _created(result, response)
    response.status_code = status.HTTP_202_ACCEPTED if result.created else status.HTTP_200_OK
    return out
