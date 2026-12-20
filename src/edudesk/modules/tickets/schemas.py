"""HTTP request/response models of the tickets module."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field


class TicketIn(BaseModel):
    subject: str = Field(min_length=3, max_length=500)
    body: str = Field(min_length=3, max_length=20_000)
    requester_email: EmailStr | None = None
    channel: Literal["chat", "api"] = "api"
    external_id: str | None = Field(default=None, max_length=128)


class WebhookTicketIn(BaseModel):
    """Generic helpdesk/CRM webhook payload."""

    external_id: str = Field(min_length=1, max_length=128)
    subject: str = Field(min_length=3, max_length=500)
    body: str = Field(min_length=3, max_length=20_000)
    requester_email: EmailStr | None = None


class InboundEmailIn(BaseModel):
    """Parsed inbound email, as posted by an email provider's inbound-parse webhook."""

    message_id: str = Field(min_length=1, max_length=128)
    from_: EmailStr = Field(alias="from")
    subject: str = Field(default="(no subject)", max_length=500)
    text: str = Field(min_length=1, max_length=50_000)


class _ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class TicketOut(_ORM):
    id: uuid.UUID
    subject: str
    body: str
    channel: str
    requester_email: str | None
    external_id: str | None
    status: str
    intent: str | None
    urgency: str | None
    language: str | None
    confidence: float | None
    total_cost_usd: float
    created_at: datetime
    updated_at: datetime


class TicketCreated(BaseModel):
    ticket: TicketOut
    created: bool


class TicketPage(BaseModel):
    items: list[TicketOut]
    total: int
    limit: int
    offset: int


class MessageOut(_ORM):
    id: uuid.UUID
    role: str
    content: str
    citations: list[dict[str, Any]]
    author: str | None
    created_at: datetime


class AgentRunOut(_ORM):
    id: uuid.UUID
    agent_name: str
    provider: str | None
    model: str | None
    status: str
    input_tokens: int
    output_tokens: int
    cost_usd: float
    latency_ms: int | None
    output: dict[str, Any] | None
    error: str | None
    started_at: datetime
    finished_at: datetime | None


class ToolCallOut(_ORM):
    id: uuid.UUID
    ticket_id: uuid.UUID | None
    tool_name: str
    arguments: dict[str, Any]
    result: dict[str, Any] | None
    side_effecting: bool
    status: str
    approved_by: str | None
    approved_at: datetime | None
    error: str | None
    created_at: datetime


class TicketDetail(BaseModel):
    ticket: TicketOut
    messages: list[MessageOut]
    agent_runs: list[AgentRunOut]
    tool_calls: list[ToolCallOut]


class DecisionIn(BaseModel):
    approve: bool
    note: str | None = Field(default=None, max_length=1000)


class ReplyIn(BaseModel):
    content: str = Field(min_length=1, max_length=20_000)
    resolve: bool = True


class ApprovalOut(BaseModel):
    tool_call: ToolCallOut
    ticket: TicketOut
