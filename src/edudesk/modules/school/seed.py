"""Demo school records, consistent with the golden tickets (GA-2291 / PG-88412 etc.),
so the agents' tool calls hit real rows in demos and end-to-end evals.

Idempotent: seeding a tenant that already has students is a no-op.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

from sqlalchemy import exists, select
from sqlalchemy.orm import Session

from edudesk.modules.school.models import (
    AttendanceDevice,
    AttendanceRecord,
    AttendanceStatus,
    FeeInvoice,
    Payment,
    Student,
)
from edudesk.modules.school.service import _recompute_status
from edudesk.modules.tenants.service import TenantContext


@dataclass(frozen=True)
class _Pay:
    reference: str
    amount: str
    method: str = "card"
    status: str = "success"
    reconciled: bool = True
    days_ago: int = 10


@dataclass(frozen=True)
class _Seed:
    admission_no: str
    name: str
    grade: int
    guardian: str
    email: str
    # code, description, amount in INR, gst_rate. School education services (tuition,
    # school-run student transport, late fees) are GST-exempt in India, so it is 0.
    lines: list[tuple[str, str, str, float]]
    payments: list[_Pay] = field(default_factory=list)
    uses_transport: bool = False
    family: str | None = None
    term: str = "2026-27 Term 2"
    absent_days: int = 0  # most recent school days marked absent by a biometric device


TUITION = "Tuition fee"
_STUDENTS = [
    _Seed(
        "GA-2291",
        "Aarav Sharma",
        4,
        "Priya Sharma",
        "priya.sharma@example.com",
        [("TUITION", TUITION, "45000.00", 0)],
        [_Pay("PG-88412", "45000.00", "upi", reconciled=False, days_ago=1)],
    ),
    _Seed(
        "GA-1840",
        "Fatima Shaikh",
        7,
        "Mariam Shaikh",
        "mariam.shaikh@example.com",
        [("TUITION", TUITION, "47500.00", 0)],
        [_Pay("PG-77120", "47500.00", days_ago=3), _Pay("PG-77131", "47500.00", days_ago=3)],
    ),
    _Seed(
        "GA-3012",
        "Omar Khan",
        5,
        "Imran Khan",
        "imran.khan@example.com",
        [("TUITION", TUITION, "42500.00", 0), ("TRANSPORT", "School bus", "6000.00", 0)],
        [_Pay("PG-30120", "48500.00", days_ago=12)],
    ),
    _Seed(
        "GA-4409",
        "Sara Ali",
        6,
        "Hassan Ali",
        "hassan.ali@example.com",
        [("TUITION", TUITION, "37500.00", 0)],
        [_Pay("PG-44090", "37500.00", days_ago=20)],
        family="F-44",
    ),
    _Seed(
        "GA-4410",
        "Yusuf Ali",
        3,
        "Hassan Ali",
        "hassan.ali@example.com",
        [("TUITION", TUITION, "35000.00", 0)],
        family="F-44",
    ),
    _Seed(
        "GA-2875",
        "Rohan Nair",
        9,
        "Anil Nair",
        "anil.nair@example.com",
        [("TUITION", TUITION, "52500.00", 0)],
        [_Pay("PG-28750", "52500.00", "netbanking", days_ago=25)],
        absent_days=6,
    ),
    _Seed(
        "GA-5120",
        "Zoya Qureshi",
        2,
        "Huda Qureshi",
        "huda.qureshi@example.com",
        [("TUITION", TUITION, "32500.00", 0)],
        [_Pay("PG-90210", "32500.00", reconciled=False, days_ago=1)],
    ),
    _Seed(
        "GA-6600",
        "Noor Ahmed",
        8,
        "Khalid Ahmed",
        "khalid.ahmed@example.com",
        [("TRANSPORT", "School bus (monthly)", "1800.00", 0)],
        [_Pay("PG-66001", "1800.00", days_ago=4), _Pay("PG-66014", "1800.00", days_ago=4)],
        uses_transport=True,
        term="2026-27 December transport",
    ),
    _Seed(
        "GA-5512",
        "Ananya Gupta",
        3,
        "Rahul Gupta",
        "rahul.gupta@example.com",
        [("TUITION", TUITION, "34000.00", 0)],
        [_Pay("PG-55120", "34000.00", "upi", reconciled=False, days_ago=1)],
    ),
    _Seed(
        "GA-7001",
        "Daniel Thomas",
        10,
        "Grace Thomas",
        "grace.thomas@example.com",
        [("TUITION", TUITION, "55000.00", 0), ("LATE_FEE", "Late payment fee", "500.00", 0)],
        [_Pay("PG-70011", "55500.00", days_ago=6)],
    ),
]


def _school_days(today: date, n: int) -> list[date]:
    days: list[date] = []
    d = today
    while len(days) < n:
        d -= timedelta(days=1)
        if d.weekday() < 5:
            days.append(d)
    return sorted(days)


def seed_demo_school(session: Session, tenant: TenantContext, *, today: date | None = None) -> int:
    """Insert the demo records for `tenant`. Returns the number of students created."""
    already = session.scalar(select(exists().where(Student.tenant_id == tenant.tenant_id)))
    if already:
        return 0
    today = today or datetime.now(UTC).date()
    now = datetime.now(UTC)
    tid = tenant.tenant_id

    for spec in _STUDENTS:
        st = Student(
            tenant_id=tid,
            admission_no=spec.admission_no,
            full_name=spec.name,
            grade=spec.grade,
            section="A",
            block="secondary" if spec.grade >= 6 else "primary",
            guardian_name=spec.guardian,
            guardian_email=spec.email,
            uses_transport=spec.uses_transport,
            family_code=spec.family,
        )
        session.add(st)
        session.flush()

        inv = FeeInvoice(
            tenant_id=tid,
            student_id=st.id,
            invoice_no=f"INV-{spec.admission_no[3:]}-T2",
            term=spec.term,
            due_date=today - timedelta(days=7),
            lines=[
                {"code": c, "description": d, "amount": a, "gst_rate": g}
                for c, d, a, g in spec.lines
            ],
            total=Decimal(0),
            status="pending",
        )
        session.add(inv)
        session.flush()
        for p in spec.payments:
            session.add(
                Payment(
                    tenant_id=tid,
                    invoice_id=inv.id,
                    reference=p.reference,
                    amount=Decimal(p.amount),
                    method=p.method,
                    status=p.status,
                    reconciled=p.reconciled,
                    paid_at=now - timedelta(days=p.days_ago),
                )
            )
            # Only reconciled payments count towards the invoice: that is exactly the
            # "paid but still pending" situation parents write in about.
            if p.reconciled and p.status == "success":
                inv.amount_paid += Decimal(p.amount)
        _recompute_status(inv)

        days = _school_days(today, 22)
        absent = set(days[-spec.absent_days :]) if spec.absent_days else set()
        for d in days:
            session.add(
                AttendanceRecord(
                    tenant_id=tid,
                    student_id=st.id,
                    day=d,
                    status=AttendanceStatus.ABSENT if d in absent else AttendanceStatus.PRESENT,
                    source="biometric",
                )
            )

    session.add_all(
        [
            AttendanceDevice(
                tenant_id=tid,
                name="BIO-PRI-01",
                block="primary",
                status="online",
                last_sync_at=now - timedelta(minutes=5),
            ),
            AttendanceDevice(
                tenant_id=tid,
                name="BIO-SEC-01",
                block="secondary",
                status="offline",
                last_sync_at=now - timedelta(days=1, hours=2),
            ),
            AttendanceDevice(
                tenant_id=tid,
                name="BIO-SEC-02",
                block="secondary",
                status="offline",
                last_sync_at=now - timedelta(days=1, hours=2),
            ),
        ]
    )
    session.flush()
    return len(_STUDENTS)
