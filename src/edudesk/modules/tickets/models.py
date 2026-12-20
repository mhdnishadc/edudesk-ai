"""Ticket lifecycle tables: tickets, messages, agent_runs, tool_calls.

Enums are stored as VARCHAR + CHECK constraint, not native Postgres ENUM types: adding
a value to a native enum needs a separate migration step outside a transaction, while
a CHECK constraint is an ordinary ALTER.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    false,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from edudesk.core.db import Base, TenantScoped, Timestamped, UUIDPk


def _check_in(column: str, enum: type[StrEnum]) -> str:
    values = ", ".join(f"'{v.value}'" for v in enum)
    return f"{column} IN ({values})"


class TicketStatus(StrEnum):
    RECEIVED = "received"
    PROCESSING = "processing"
    AWAITING_APPROVAL = "awaiting_approval"
    NEEDS_REVIEW = "needs_review"  # below the confidence threshold: a human answers
    RESOLVED = "resolved"
    ESCALATED = "escalated"  # an error or a guardrail fired: a human owns it
    FAILED = "failed"


class Intent(StrEnum):
    BILLING = "billing"
    TECHNICAL = "technical"
    GENERAL = "general"


class Urgency(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class MessageRole(StrEnum):
    CUSTOMER = "customer"
    AGENT = "agent"
    HUMAN_AGENT = "human_agent"
    SYSTEM = "system"


class RunStatus(StrEnum):
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    INTERRUPTED = "interrupted"


class ToolCallStatus(StrEnum):
    PENDING_APPROVAL = "pending_approval"
    APPROVED = "approved"
    REJECTED = "rejected"
    EXECUTED = "executed"
    FAILED = "failed"


class Ticket(UUIDPk, TenantScoped, Timestamped, Base):
    __tablename__ = "tickets"
    __table_args__ = (
        # The webhook idempotency key: a retried delivery cannot create a second ticket.
        UniqueConstraint("tenant_id", "idempotency_key", name="uq_tickets_tenant_idempotency"),
        CheckConstraint(_check_in("status", TicketStatus), name="status"),
        CheckConstraint(f"intent IS NULL OR {_check_in('intent', Intent)}", name="intent"),
        CheckConstraint(f"urgency IS NULL OR {_check_in('urgency', Urgency)}", name="urgency"),
        CheckConstraint("confidence IS NULL OR confidence BETWEEN 0 AND 1", name="confidence"),
        Index("ix_tickets_tenant_status_created", "tenant_id", "status", "created_at"),
    )

    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    external_id: Mapped[str | None] = mapped_column(String(128))
    channel: Mapped[str] = mapped_column(String(32), server_default="webhook", nullable=False)
    requester_email: Mapped[str | None] = mapped_column(String(320))
    subject: Mapped[str] = mapped_column(String(500), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(
        String(32), server_default=TicketStatus.RECEIVED.value, nullable=False
    )
    intent: Mapped[str | None] = mapped_column(String(32))
    urgency: Mapped[str | None] = mapped_column(String(16))
    language: Mapped[str | None] = mapped_column(String(8))
    confidence: Mapped[float | None]
    total_cost_usd: Mapped[Decimal] = mapped_column(
        Numeric(10, 6), server_default="0", nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class Message(UUIDPk, TenantScoped, Timestamped, Base):
    __tablename__ = "messages"
    __table_args__ = (CheckConstraint(_check_in("role", MessageRole), name="role"),)

    ticket_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tickets.id", ondelete="CASCADE"), index=True, nullable=False
    )
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    citations: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, server_default="[]", nullable=False
    )
    author: Mapped[str | None] = mapped_column(String(200))


class AgentRun(UUIDPk, TenantScoped, Base):
    """One agent invocation (router, billing specialist and so on): cost and latency
    accounting per step, and the join key to the Langfuse trace."""

    __tablename__ = "agent_runs"
    __table_args__ = (CheckConstraint(_check_in("status", RunStatus), name="status"),)

    ticket_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tickets.id", ondelete="CASCADE"), index=True, nullable=False
    )
    agent_name: Mapped[str] = mapped_column(String(64), nullable=False)
    provider: Mapped[str | None] = mapped_column(String(32))
    model: Mapped[str | None] = mapped_column(String(100))
    status: Mapped[str] = mapped_column(
        String(16), server_default=RunStatus.RUNNING.value, nullable=False
    )
    input_tokens: Mapped[int] = mapped_column(Integer, server_default="0", nullable=False)
    output_tokens: Mapped[int] = mapped_column(Integer, server_default="0", nullable=False)
    cost_usd: Mapped[Decimal] = mapped_column(Numeric(10, 6), server_default="0", nullable=False)
    latency_ms: Mapped[int | None] = mapped_column(Integer)
    steps: Mapped[int] = mapped_column(Integer, server_default="0", nullable=False)
    output: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    error: Mapped[str | None] = mapped_column(Text)
    trace_id: Mapped[str | None] = mapped_column(String(64))
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ToolCall(UUIDPk, TenantScoped, Timestamped, Base):
    """Audit log of every tool the agents called, including who approved the
    side-effecting ones. The idempotency key makes a retried refund a no-op."""

    __tablename__ = "tool_calls"
    __table_args__ = (
        UniqueConstraint("tenant_id", "idempotency_key", name="uq_tool_calls_tenant_idempotency"),
        CheckConstraint(_check_in("status", ToolCallStatus), name="status"),
        CheckConstraint(
            "approved_by IS NULL OR side_effecting", name="approval_only_for_side_effects"
        ),
    )

    # Null for ad-hoc calls made over MCP outside any ticket.
    ticket_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("tickets.id", ondelete="CASCADE"), index=True
    )
    agent_run_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("agent_runs.id", ondelete="SET NULL"), index=True
    )
    tool_name: Mapped[str] = mapped_column(String(64), nullable=False)
    arguments: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    result: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    side_effecting: Mapped[bool] = mapped_column(Boolean, server_default=false(), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    approved_by: Mapped[str | None] = mapped_column(String(200))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error: Mapped[str | None] = mapped_column(Text)
