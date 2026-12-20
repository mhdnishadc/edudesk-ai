"""School records: the "live data" of the school-management SaaS that the agents'
tools read and (with human approval) change.

In the real product these tables belong to the core SaaS; EduDesk would reach them
through an internal API. Keeping them as a module with its own service functions
means that swap only touches `school/service.py`.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    false,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from edudesk.core.db import Base, TenantScoped, Timestamped, UUIDPk

Money = Numeric(12, 2)


def _check_in(column: str, enum: type[StrEnum]) -> str:
    values = ", ".join(f"'{v.value}'" for v in enum)
    return f"{column} IN ({values})"


class InvoiceStatus(StrEnum):
    PENDING = "pending"
    PARTIALLY_PAID = "partially_paid"
    PAID = "paid"
    OVERDUE = "overdue"


class PaymentStatus(StrEnum):
    SUCCESS = "success"
    PENDING = "pending"
    FAILED = "failed"
    REVERSED = "reversed"
    REFUNDED = "refunded"
    PARTIALLY_REFUNDED = "partially_refunded"


class AttendanceStatus(StrEnum):
    PRESENT = "present"
    ABSENT = "absent"
    LATE = "late"


class Student(UUIDPk, TenantScoped, Timestamped, Base):
    __tablename__ = "students"
    __table_args__ = (
        UniqueConstraint("tenant_id", "admission_no", name="uq_students_tenant_admission"),
    )

    admission_no: Mapped[str] = mapped_column(String(32), nullable=False)
    full_name: Mapped[str] = mapped_column(String(200), nullable=False)
    grade: Mapped[int] = mapped_column(nullable=False)
    section: Mapped[str] = mapped_column(String(8), nullable=False)
    block: Mapped[str] = mapped_column(String(32), nullable=False)  # primary | secondary
    guardian_name: Mapped[str] = mapped_column(String(200), nullable=False)
    guardian_email: Mapped[str] = mapped_column(String(320), index=True, nullable=False)
    uses_transport: Mapped[bool] = mapped_column(Boolean, server_default=false(), nullable=False)
    family_code: Mapped[str | None] = mapped_column(String(32))  # siblings share it


class FeeInvoice(UUIDPk, TenantScoped, Timestamped, Base):
    __tablename__ = "fee_invoices"
    __table_args__ = (
        UniqueConstraint("tenant_id", "invoice_no", name="uq_fee_invoices_tenant_invoice_no"),
        CheckConstraint(_check_in("status", InvoiceStatus), name="status"),
    )

    student_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("students.id", ondelete="CASCADE"), index=True, nullable=False
    )
    invoice_no: Mapped[str] = mapped_column(String(32), nullable=False)
    term: Mapped[str] = mapped_column(String(32), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), server_default="INR", nullable=False)
    due_date: Mapped[date] = mapped_column(Date, nullable=False)
    # [{"code": "TUITION", "description": "...", "amount": "45000.00", "gst_rate": 0}]
    lines: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False)
    total: Mapped[Decimal] = mapped_column(Money, nullable=False)
    amount_paid: Mapped[Decimal] = mapped_column(Money, server_default="0", nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    # Append-only audit of every change made through update_fee_record.
    adjustments: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, server_default="[]", nullable=False
    )


class Payment(UUIDPk, TenantScoped, Timestamped, Base):
    __tablename__ = "payments"
    __table_args__ = (
        UniqueConstraint("tenant_id", "reference", name="uq_payments_tenant_reference"),
        CheckConstraint(_check_in("status", PaymentStatus), name="status"),
        CheckConstraint("amount > 0", name="amount_positive"),
    )

    invoice_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("fee_invoices.id", ondelete="CASCADE"), index=True, nullable=False
    )
    reference: Mapped[str] = mapped_column(String(32), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Money, nullable=False)
    amount_refunded: Mapped[Decimal] = mapped_column(Money, server_default="0", nullable=False)
    method: Mapped[str] = mapped_column(String(16), nullable=False)  # card | upi | netbanking
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    # False until the 2-hourly reconciliation job matches it to the invoice.
    reconciled: Mapped[bool] = mapped_column(Boolean, server_default=false(), nullable=False)
    paid_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class Refund(UUIDPk, TenantScoped, Timestamped, Base):
    __tablename__ = "refunds"
    __table_args__ = (
        UniqueConstraint("tenant_id", "reference", name="uq_refunds_tenant_reference"),
        CheckConstraint("amount > 0", name="amount_positive"),
    )

    payment_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("payments.id", ondelete="CASCADE"), index=True, nullable=False
    )
    reference: Mapped[str] = mapped_column(String(32), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Money, nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(16), server_default="initiated", nullable=False)
    approved_by: Mapped[str] = mapped_column(String(200), nullable=False)


class AttendanceRecord(UUIDPk, TenantScoped, Base):
    __tablename__ = "attendance_records"
    __table_args__ = (
        UniqueConstraint("student_id", "day", name="uq_attendance_records_student_day"),
        CheckConstraint(_check_in("status", AttendanceStatus), name="status"),
        Index("ix_attendance_records_tenant_day", "tenant_id", "day"),
    )

    student_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("students.id", ondelete="CASCADE"), nullable=False
    )
    day: Mapped[date] = mapped_column(Date, nullable=False)
    status: Mapped[str] = mapped_column(String(8), nullable=False)
    source: Mapped[str] = mapped_column(String(16), nullable=False)  # biometric | manual | app


class AttendanceDevice(UUIDPk, TenantScoped, Base):
    __tablename__ = "attendance_devices"

    name: Mapped[str] = mapped_column(String(64), nullable=False)
    block: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)  # online | offline
    last_sync_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
