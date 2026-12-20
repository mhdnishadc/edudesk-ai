"""Eval storage. Golden cases live in git (evals/golden/*.jsonl) as the source of truth
and are synced into eval_cases. Every run writes one eval_results row per case, so
scores can be compared across commits and models."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import Boolean, Float, ForeignKey, Index, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from edudesk.core.db import Base, TenantScoped, Timestamped, UUIDPk


class EvalCase(UUIDPk, TenantScoped, Timestamped, Base):
    __tablename__ = "eval_cases"
    __table_args__ = (UniqueConstraint("tenant_id", "case_key", name="uq_eval_cases_tenant_key"),)

    case_key: Mapped[str] = mapped_column(String(64), nullable=False)
    subject: Mapped[str] = mapped_column(String(500), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    expected_intent: Mapped[str] = mapped_column(String(32), nullable=False)
    expected_urgency: Mapped[str] = mapped_column(String(16), nullable=False)
    expected_language: Mapped[str] = mapped_column(String(8), nullable=False)
    expected_tools: Mapped[list[str]] = mapped_column(JSONB, server_default="[]", nullable=False)
    expected_sources: Mapped[list[str]] = mapped_column(JSONB, server_default="[]", nullable=False)
    requires_approval: Mapped[bool] = mapped_column(Boolean, nullable=False)
    reference_answer: Mapped[str] = mapped_column(Text, nullable=False)
    tags: Mapped[list[str]] = mapped_column(JSONB, server_default="[]", nullable=False)


class EvalResult(UUIDPk, TenantScoped, Timestamped, Base):
    __tablename__ = "eval_results"
    __table_args__ = (Index("ix_eval_results_run_suite", "run_id", "suite"),)

    run_id: Mapped[uuid.UUID] = mapped_column(nullable=False)  # groups one suite execution
    suite: Mapped[str] = mapped_column(String(32), nullable=False)  # retrieval|routing|answer
    eval_case_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("eval_cases.id", ondelete="CASCADE"), index=True, nullable=False
    )
    git_sha: Mapped[str | None] = mapped_column(String(40))
    config: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default="{}", nullable=False)
    passed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    score: Mapped[float] = mapped_column(Float, nullable=False)
    details: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default="{}", nullable=False)
