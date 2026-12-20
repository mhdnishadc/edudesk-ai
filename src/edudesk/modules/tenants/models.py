from __future__ import annotations

from sqlalchemy import Boolean, String, true
from sqlalchemy.orm import Mapped, mapped_column

from edudesk.core.db import Base, Timestamped, UUIDPk


class Tenant(UUIDPk, Timestamped, Base):
    """A customer school (or school group). The root of all tenant isolation."""

    __tablename__ = "tenants"

    slug: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    api_key_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    # Needed in plaintext to recompute HMACs. In production, encrypt at rest (KMS / pgcrypto).
    webhook_secret: Mapped[str] = mapped_column(String(128), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, server_default=true(), nullable=False)
