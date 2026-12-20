from decimal import Decimal

import pytest
from sqlalchemy import select

from edudesk.modules.school.models import Payment, Refund
from edudesk.modules.school.seed import seed_demo_school
from edudesk.modules.tickets import service as tickets
from edudesk.modules.tickets.models import ToolCallStatus
from edudesk.modules.tools import catalog  # noqa: F401
from edudesk.modules.tools import registry as tools

pytestmark = pytest.mark.integration


@pytest.fixture
def school(db_session, make_tenant):  # type: ignore[no-untyped-def]
    ctx, _ = make_tenant()
    seed_demo_school(db_session, ctx)
    t = tickets.create_ticket(
        db_session, ctx, tickets.NewTicket(subject="Paid twice", body="PG-77120 PG-77131")
    ).ticket
    return ctx, tools.ToolContext(
        tenant=ctx, ticket_id=t.id, requester_email="grace.thomas@example.com"
    )


def test_fee_status_flags_duplicates_and_is_audited(db_session, school) -> None:  # type: ignore[no-untyped-def]
    _, tctx = school
    call = tools.execute_read_only(db_session, tctx, "get_fee_status", {"admission_no": "GA-1840"})
    assert call.status == ToolCallStatus.EXECUTED and call.ticket_id == tctx.ticket_id
    inv = call.result["students"][0]["invoices"][0]
    assert inv["flags"]["duplicate_payment_suspected"] is True
    # Same call again on the same ticket: the audited result is reused.
    again = tools.execute_read_only(db_session, tctx, "get_fee_status", {"admission_no": "GA-1840"})
    assert again.id == call.id


def test_requester_lookup_never_takes_an_email_from_arguments(db_session, school) -> None:  # type: ignore[no-untyped-def]
    _, tctx = school
    with pytest.raises(tools.ToolArgumentError):
        tools.execute_read_only(db_session, tctx, "get_fee_status", {"guardian_email": "x@y.z"})
    call = tools.execute_read_only(
        db_session, tctx, "get_fee_status", {"use_requester_email": True}
    )
    assert call.result["students"][0]["admission_no"] == "GA-7001"


def test_tenant_isolation(db_session, school, make_tenant) -> None:  # type: ignore[no-untyped-def]
    other, _ = make_tenant()
    call = tools.execute_read_only(
        db_session, tools.ToolContext(tenant=other), "get_fee_status", {"admission_no": "GA-1840"}
    )
    assert call.status == ToolCallStatus.FAILED and "no matching student" in call.result["error"]


def test_side_effects_need_approval_and_run_once(db_session, school) -> None:  # type: ignore[no-untyped-def]
    ctx, tctx = school
    args = {"payment_reference": "PG-77131", "amount": 47500, "reason": "duplicate payment"}
    with pytest.raises(tools.ApprovalRequiredError):
        tools.execute_read_only(db_session, tctx, "issue_refund", args)

    call = tools.propose(db_session, tctx, "issue_refund", args)
    assert call.status == ToolCallStatus.PENDING_APPROVAL
    assert db_session.scalars(select(Refund).where(Refund.tenant_id == ctx.tenant_id)).all() == []

    tools.decide(db_session, tctx, call, approve=True, approver="finance@school")
    tools.decide(db_session, tctx, call, approve=True, approver="finance@school")  # retried job
    assert call.status == ToolCallStatus.EXECUTED and call.approved_by == "finance@school"
    refunds = db_session.scalars(select(Refund).where(Refund.tenant_id == ctx.tenant_id)).all()
    assert len(refunds) == 1 and refunds[0].amount == Decimal("47500.00")
    payment = db_session.scalar(
        select(Payment).where(Payment.reference == "PG-77131", Payment.tenant_id == ctx.tenant_id)
    )
    assert payment.status == "refunded"


def test_business_rules_fail_the_call_without_partial_writes(db_session, school) -> None:  # type: ignore[no-untyped-def]
    ctx, tctx = school
    call = tools.propose(
        db_session,
        tctx,
        "issue_refund",
        {"payment_reference": "PG-77131", "amount": 99999, "reason": "too much"},
    )
    tools.decide(db_session, tctx, call, approve=True, approver="finance@school")
    assert call.status == ToolCallStatus.FAILED and "limit" in call.error
    assert (
        db_session.scalar(
            select(Payment).where(
                Payment.reference == "PG-77131", Payment.tenant_id == ctx.tenant_id
            )
        ).status
        == "success"
    )


def test_fee_correction(db_session, school) -> None:  # type: ignore[no-untyped-def]
    _, tctx = school
    call = tools.propose(
        db_session,
        tctx,
        "update_fee_record",
        {
            "invoice_no": "INV-3012-T2",
            "action": "remove_line",
            "line_code": "TRANSPORT",
            "reason": "does not use the bus",
        },
    )
    tools.decide(db_session, tctx, call, approve=True, approver="finance@school")
    assert call.result["total_after"] == "42500.00" and call.result["credit_due"] == "6000.00"
