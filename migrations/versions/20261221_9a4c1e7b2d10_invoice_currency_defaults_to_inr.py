"""invoice currency defaults to INR

EduDesk serves schools in India: fees, payments and refunds are in Indian rupees.
Only the column default changes; existing rows keep their currency, because
relabelling an amount without converting it would corrupt it.

Revision ID: 9a4c1e7b2d10
Revises: 6e186fed2ad7
Create Date: 2026-12-21 10:00:00.000000
"""

from collections.abc import Sequence

from alembic import op

revision: str = "9a4c1e7b2d10"
down_revision: str | None = "6e186fed2ad7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.alter_column("fee_invoices", "currency", server_default="INR")


def downgrade() -> None:
    op.alter_column("fee_invoices", "currency", server_default="AED")
