"""Domain operations on school records. Every function takes a TenantContext and
filters on it: a tool can never read or change another school's data.

Results are plain JSON-safe dicts because they go straight into tool results,
LLM prompts and the audit log.
"""

from __future__ import annotations

import uuid
from collections import Counter
from datetime import UTC, date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Literal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from edudesk.modules.school.models import (
    AttendanceDevice,
    AttendanceRecord,
    AttendanceStatus,
    FeeInvoice,
    InvoiceStatus,
    Payment,
    PaymentStatus,
    Refund,
    Student,
)
from edudesk.modules.tenants.service import TenantContext

CENT = Decimal("0.01")
_COUNTED = (PaymentStatus.SUCCESS, PaymentStatus.PARTIALLY_REFUNDED)

FeeAction = Literal["remove_line", "apply_concession", "waive_late_fee"]


class RecordNotFoundError(LookupError):
    """The requested student, invoice or payment does not exist for this tenant."""


class BusinessRuleError(ValueError):
    """The operation is well-formed but not allowed (refund above paid amount, ...)."""


def _money(value: Decimal | float | str) -> Decimal:
    return Decimal(str(value)).quantize(CENT, rounding=ROUND_HALF_UP)


# --- serialisers --------------------------------------------------------------


def _student_out(s: Student) -> dict[str, Any]:
    return {
        "admission_no": s.admission_no,
        "name": s.full_name,
        "grade": s.grade,
        "section": s.section,
        "block": s.block,
        "uses_transport": s.uses_transport,
    }


def _payment_out(p: Payment) -> dict[str, Any]:
    return {
        "reference": p.reference,
        "amount": str(p.amount),
        "amount_refunded": str(p.amount_refunded),
        "method": p.method,
        "status": p.status,
        "reconciled": p.reconciled,
        "paid_at": p.paid_at.isoformat(),
    }


def _invoice_out(inv: FeeInvoice, payments: list[Payment]) -> dict[str, Any]:
    refs = Counter(_money(p.amount) for p in payments if p.status in _COUNTED)
    return {
        "invoice_no": inv.invoice_no,
        "term": inv.term,
        "currency": inv.currency,
        "due_date": inv.due_date.isoformat(),
        "lines": inv.lines,
        "total": str(inv.total),
        "amount_paid": str(inv.amount_paid),
        "status": inv.status,
        "adjustments": inv.adjustments,
        "payments": [_payment_out(p) for p in payments],
        # Facts the agent would otherwise have to work out (and might get wrong).
        "flags": {
            "duplicate_payment_suspected": any(n > 1 for n in refs.values()),
            "unreconciled_payment": any(
                p.status == PaymentStatus.SUCCESS and not p.reconciled for p in payments
            ),
            "has_late_fee": any(line["code"] == "LATE_FEE" for line in inv.lines),
        },
    }


# --- reads --------------------------------------------------------------------


def _students_for(
    session: Session,
    tenant: TenantContext,
    *,
    admission_no: str | None,
    payment_reference: str | None,
    guardian_email: str | None,
) -> list[Student]:
    base = select(Student).where(Student.tenant_id == tenant.tenant_id)
    if admission_no:
        return list(session.scalars(base.where(Student.admission_no == admission_no.upper())))
    if payment_reference:
        stmt = (
            base.join(FeeInvoice, FeeInvoice.student_id == Student.id)
            .join(Payment, Payment.invoice_id == FeeInvoice.id)
            .where(Payment.reference == payment_reference.upper())
        )
        return list(session.scalars(stmt))
    if guardian_email:
        stmt = base.where(func.lower(Student.guardian_email) == guardian_email.lower())
        return list(session.scalars(stmt.order_by(Student.admission_no)))
    return []


def get_fee_status(
    session: Session,
    tenant: TenantContext,
    *,
    admission_no: str | None = None,
    payment_reference: str | None = None,
    guardian_email: str | None = None,
) -> dict[str, Any]:
    students = _students_for(
        session,
        tenant,
        admission_no=admission_no,
        payment_reference=payment_reference,
        guardian_email=guardian_email,
    )
    if not students:
        raise RecordNotFoundError("no matching student for this school")
    out = []
    for st in students:
        invoices = session.scalars(
            select(FeeInvoice)
            .where(FeeInvoice.tenant_id == tenant.tenant_id, FeeInvoice.student_id == st.id)
            .order_by(FeeInvoice.due_date.desc())
        ).all()
        inv_out = []
        for inv in invoices:
            payments = session.scalars(
                select(Payment)
                .where(Payment.tenant_id == tenant.tenant_id, Payment.invoice_id == inv.id)
                .order_by(Payment.paid_at)
            ).all()
            inv_out.append(_invoice_out(inv, list(payments)))
        out.append(_student_out(st) | {"invoices": inv_out})
    return {"students": out}


def get_attendance(
    session: Session,
    tenant: TenantContext,
    *,
    admission_no: str | None = None,
    block: str | None = None,
    days: int = 30,
    today: date | None = None,
) -> dict[str, Any]:
    today = today or datetime.now(UTC).date()
    since = today - timedelta(days=days)
    result: dict[str, Any] = {"window_days": days, "since": since.isoformat()}

    if admission_no:
        student = session.scalar(
            select(Student).where(
                Student.tenant_id == tenant.tenant_id,
                Student.admission_no == admission_no.upper(),
            )
        )
        if student is None:
            raise RecordNotFoundError(f"no student {admission_no}")
        rows = session.scalars(
            select(AttendanceRecord)
            .where(
                AttendanceRecord.tenant_id == tenant.tenant_id,
                AttendanceRecord.student_id == student.id,
                AttendanceRecord.day >= since,
            )
            .order_by(AttendanceRecord.day)
        ).all()
        counts = Counter(r.status for r in rows)
        marked = len(rows)
        present = counts[AttendanceStatus.PRESENT] + counts[AttendanceStatus.LATE]
        result["student"] = _student_out(student) | {
            "days_marked": marked,
            "present": counts[AttendanceStatus.PRESENT],
            "late": counts[AttendanceStatus.LATE],
            "absent": counts[AttendanceStatus.ABSENT],
            "attendance_pct": round(100 * present / marked, 1) if marked else None,
            "absences": [
                {"day": r.day.isoformat(), "source": r.source}
                for r in rows
                if r.status == AttendanceStatus.ABSENT
            ],
        }
        block = block or student.block

    devices = select(AttendanceDevice).where(AttendanceDevice.tenant_id == tenant.tenant_id)
    if block:
        devices = devices.where(AttendanceDevice.block == block)
    result["devices"] = [
        {
            "name": d.name,
            "block": d.block,
            "status": d.status,
            "last_sync_at": d.last_sync_at.isoformat() if d.last_sync_at else None,
        }
        for d in session.scalars(devices.order_by(AttendanceDevice.name))
    ]
    return result


def _payment(session: Session, tenant: TenantContext, reference: str) -> Payment:
    p = session.scalar(
        select(Payment)
        .where(Payment.tenant_id == tenant.tenant_id, Payment.reference == reference.upper())
        .with_for_update()  # serialise concurrent refunds of one payment
    )
    if p is None:
        raise RecordNotFoundError(f"no payment {reference}")
    return p


def _invoice(session: Session, tenant: TenantContext, invoice_no: str) -> FeeInvoice:
    inv = session.scalar(
        select(FeeInvoice)
        .where(FeeInvoice.tenant_id == tenant.tenant_id, FeeInvoice.invoice_no == invoice_no)
        .with_for_update()
    )
    if inv is None:
        raise RecordNotFoundError(f"no invoice {invoice_no}")
    return inv


# --- writes (only ever reached through an approved tool call) ------------------


def issue_refund(
    session: Session,
    tenant: TenantContext,
    *,
    payment_reference: str,
    amount: Decimal | float | str,
    reason: str,
    approved_by: str,
    max_amount: float,
) -> dict[str, Any]:
    amt = _money(amount)
    if amt <= 0:
        raise BusinessRuleError("refund amount must be positive")
    if amt > _money(max_amount):
        raise BusinessRuleError(f"refund above the {max_amount} limit needs finance, not support")
    payment = _payment(session, tenant, payment_reference)
    if payment.status not in _COUNTED:
        raise BusinessRuleError(f"payment {payment.reference} is {payment.status}")
    refundable = payment.amount - payment.amount_refunded
    if amt > refundable:
        raise BusinessRuleError(f"only {refundable} of {payment.reference} is refundable")

    payment.amount_refunded += amt
    payment.status = (
        PaymentStatus.REFUNDED
        if payment.amount_refunded == payment.amount
        else PaymentStatus.PARTIALLY_REFUNDED
    )
    refund = Refund(
        tenant_id=tenant.tenant_id,
        payment_id=payment.id,
        reference=f"RF-{uuid.uuid4().hex[:8].upper()}",
        amount=amt,
        reason=reason,
        approved_by=approved_by,
    )
    session.add(refund)
    inv = session.get(FeeInvoice, payment.invoice_id)
    if inv is not None:
        inv.amount_paid = max(Decimal(0), inv.amount_paid - amt)
        _recompute_status(inv)
    session.flush()
    return {
        "refund_reference": refund.reference,
        "payment_reference": payment.reference,
        "amount": str(amt),
        "status": refund.status,
        "payment_status": payment.status,
        "expected_in": "5-7 working days",
    }


def _recompute_status(inv: FeeInvoice) -> None:
    inv.total = _money(sum((Decimal(str(line["amount"])) for line in inv.lines), Decimal(0)))
    if inv.amount_paid >= inv.total:
        inv.status = InvoiceStatus.PAID
    elif inv.amount_paid > 0:
        inv.status = InvoiceStatus.PARTIALLY_PAID
    else:
        overdue = inv.due_date < datetime.now(UTC).date()
        inv.status = InvoiceStatus.OVERDUE if overdue else InvoiceStatus.PENDING


def update_fee_record(
    session: Session,
    tenant: TenantContext,
    *,
    invoice_no: str,
    action: FeeAction,
    reason: str,
    approved_by: str,
    line_code: str | None = None,
    percent: float | None = None,
) -> dict[str, Any]:
    inv = _invoice(session, tenant, invoice_no)
    lines = [dict(line) for line in inv.lines]
    change: dict[str, Any] = {"action": action, "reason": reason, "by": approved_by}

    if action == "waive_late_fee":
        line_code = "LATE_FEE"
        action = "remove_line"
    if action == "remove_line":
        if not line_code:
            raise BusinessRuleError("line_code is required")
        kept = [line for line in lines if line["code"] != line_code.upper()]
        if len(kept) == len(lines):
            raise BusinessRuleError(f"invoice has no {line_code} line")
        change["removed"] = [line for line in lines if line["code"] == line_code.upper()]
        lines = kept
    elif action == "apply_concession":
        if percent is None or not 0 < percent <= 50:
            raise BusinessRuleError("concession percent must be in (0, 50]")
        code = (line_code or "TUITION").upper()
        base = next((line for line in lines if line["code"] == code), None)
        if base is None:
            raise BusinessRuleError(f"invoice has no {code} line")
        if any(line["code"] == f"CONCESSION_{code}" for line in lines):
            raise BusinessRuleError("concession already applied")
        discount = -_money(Decimal(str(base["amount"])) * Decimal(str(percent)) / 100)
        lines.append(
            {
                "code": f"CONCESSION_{code}",
                "description": f"{percent:g}% concession on {code.lower()}",
                "amount": str(discount),
                "gst_rate": 0,
            }
        )
        change["added"] = lines[-1]
    else:
        raise BusinessRuleError(f"unknown action {action}")

    before = str(inv.total)
    inv.lines = lines
    _recompute_status(inv)
    # Overpayment after a correction is refunded separately (issue_refund).
    credit = max(Decimal(0), inv.amount_paid - inv.total)
    change |= {"at": datetime.now(UTC).isoformat(), "total_before": before}
    inv.adjustments = [*inv.adjustments, change]
    session.flush()
    return {
        "invoice_no": inv.invoice_no,
        "total_before": before,
        "total_after": str(inv.total),
        "status": inv.status,
        "credit_due": str(_money(credit)),
    }
