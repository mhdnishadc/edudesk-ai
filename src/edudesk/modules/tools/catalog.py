"""The tools agents (and MCP clients) can call. Importing this module registers them.

Argument models are the contract: they are validated before any handler runs, and
their JSON schema is what the MCP server and the LLM planner see.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy.orm import Session

from edudesk.core.config import get_settings
from edudesk.modules.school import service as school
from edudesk.modules.tickets import service as tickets
from edudesk.modules.tools.registry import ToolContext, ToolSpec, register

ADMISSION = r"^[A-Za-z]{2}-\d{3,6}$"
PAYMENT_REF = r"^[A-Za-z]{2}-\d{3,8}$"


class _Args(BaseModel):
    model_config = ConfigDict(extra="forbid")


class FeeStatusArgs(_Args):
    admission_no: str | None = Field(default=None, pattern=ADMISSION)
    payment_reference: str | None = Field(default=None, pattern=PAYMENT_REF)
    use_requester_email: bool = Field(
        default=False,
        description="Look up the children of the ticket's requester (no id in the ticket)",
    )

    @model_validator(mode="after")
    def _one_key(self) -> FeeStatusArgs:
        if not (self.admission_no or self.payment_reference or self.use_requester_email):
            raise ValueError("give admission_no, payment_reference or use_requester_email")
        return self


def _fee_status(session: Session, ctx: ToolContext, a: FeeStatusArgs) -> dict[str, Any]:
    email = ctx.requester_email if a.use_requester_email else None
    if a.use_requester_email and not email:
        raise LookupError("the ticket has no requester email to look up")
    return school.get_fee_status(
        session,
        ctx.tenant,
        admission_no=a.admission_no,
        payment_reference=a.payment_reference,
        guardian_email=email,
    )


class AttendanceArgs(_Args):
    admission_no: str | None = Field(default=None, pattern=ADMISSION)
    block: Literal["primary", "secondary"] | None = None
    days: int = Field(default=30, ge=1, le=120)


def _attendance(session: Session, ctx: ToolContext, a: AttendanceArgs) -> dict[str, Any]:
    return school.get_attendance(
        session, ctx.tenant, admission_no=a.admission_no, block=a.block, days=a.days
    )


class SearchTicketsArgs(_Args):
    query: str = Field(min_length=2, max_length=500)
    limit: int = Field(default=5, ge=1, le=20)


def _search_tickets(session: Session, ctx: ToolContext, a: SearchTicketsArgs) -> dict[str, Any]:
    hits = tickets.search_similar(
        session, ctx.tenant, a.query, exclude=ctx.ticket_id, limit=a.limit
    )
    return {"tickets": hits, "count": len(hits)}


class RefundArgs(_Args):
    payment_reference: str = Field(pattern=PAYMENT_REF)
    amount: float = Field(gt=0)
    reason: str = Field(min_length=5, max_length=500)


def _refund(session: Session, ctx: ToolContext, a: RefundArgs) -> dict[str, Any]:
    return school.issue_refund(
        session,
        ctx.tenant,
        payment_reference=a.payment_reference,
        amount=a.amount,
        reason=a.reason,
        approved_by=ctx.actor,
        max_amount=get_settings().max_refund_amount,
    )


class FeeUpdateArgs(_Args):
    invoice_no: str = Field(pattern=r"^INV-[A-Za-z0-9-]{3,24}$")
    action: Literal["remove_line", "apply_concession", "waive_late_fee"]
    line_code: str | None = Field(default=None, pattern=r"^[A-Z_]{3,32}$")
    percent: float | None = Field(default=None, gt=0, le=50)
    reason: str = Field(min_length=5, max_length=500)


def _fee_update(session: Session, ctx: ToolContext, a: FeeUpdateArgs) -> dict[str, Any]:
    return school.update_fee_record(
        session,
        ctx.tenant,
        invoice_no=a.invoice_no,
        action=a.action,
        line_code=a.line_code,
        percent=a.percent,
        reason=a.reason,
        approved_by=ctx.actor,
    )


GET_FEE_STATUS = register(
    ToolSpec(
        "get_fee_status",
        "Fee invoices, payments (with reconciliation state) and refunds for a student, "
        "found by admission number, payment reference, or the ticket requester's email.",
        FeeStatusArgs,
        _fee_status,
    )
)
GET_ATTENDANCE = register(
    ToolSpec(
        "get_attendance",
        "Attendance summary for a student (percentage, absences and their source) and the "
        "sync status of the biometric devices of a block.",
        AttendanceArgs,
        _attendance,
    )
)
SEARCH_TICKETS = register(
    ToolSpec(
        "search_tickets",
        "Similar tickets from the last 30 days: spot incidents affecting many users and "
        "follow up on earlier requests.",
        SearchTicketsArgs,
        _search_tickets,
    )
)
ISSUE_REFUND = register(
    ToolSpec(
        "issue_refund",
        "Refund (part of) a successful payment. Changes money: always needs human approval.",
        RefundArgs,
        _refund,
        side_effecting=True,
    )
)
UPDATE_FEE_RECORD = register(
    ToolSpec(
        "update_fee_record",
        "Correct an invoice: remove a wrongly charged line, apply a concession, or waive a "
        "late fee. Changes money: always needs human approval.",
        FeeUpdateArgs,
        _fee_update,
        side_effecting=True,
    )
)

READ_ONLY_TOOLS = frozenset({"get_fee_status", "get_attendance", "search_tickets"})
SIDE_EFFECTING_TOOLS = frozenset({"issue_refund", "update_fee_record"})
