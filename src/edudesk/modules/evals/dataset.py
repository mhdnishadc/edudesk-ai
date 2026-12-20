"""Golden ticket dataset: schema, loader and sync into eval_cases.

JSONL in git is the source of truth: diffable, reviewable in PRs, and versioned with
the code that is evaluated against it.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from edudesk.modules.evals.models import EvalCase
from edudesk.modules.tenants.service import TenantContext
from edudesk.modules.tickets.models import Intent, Urgency

# The tool catalogue the MCP server will expose (Week 2). It is declared here so the
# golden set is validated against it today.
READ_ONLY_TOOLS = frozenset({"get_fee_status", "get_attendance", "search_tickets"})
SIDE_EFFECTING_TOOLS = frozenset({"issue_refund", "update_fee_record"})
KNOWN_TOOLS = READ_ONLY_TOOLS | SIDE_EFFECTING_TOOLS
SUPPORTED_LANGUAGES = frozenset({"en", "ar", "hi", "ml"})


class GoldenTicket(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str = Field(pattern=r"^T\d{3}$")
    subject: str = Field(min_length=3)
    body: str = Field(min_length=10)
    language: str
    expected_intent: Intent
    expected_urgency: Urgency
    expected_tools: list[str] = Field(default_factory=list)
    requires_approval: bool = False
    expected_sources: list[str] = Field(default_factory=list)
    reference_answer: str = Field(min_length=10)
    tags: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if self.language not in SUPPORTED_LANGUAGES:
            raise ValueError(f"unsupported language {self.language!r}")
        unknown = set(self.expected_tools) - KNOWN_TOOLS
        if unknown:
            raise ValueError(f"unknown tools {sorted(unknown)}")
        needs_approval = bool(set(self.expected_tools) & SIDE_EFFECTING_TOOLS)
        if needs_approval != self.requires_approval:
            raise ValueError("requires_approval must be true iff a side-effecting tool is expected")
        return self

    @property
    def query(self) -> str:
        return f"{self.subject}\n{self.body}"


def load_golden(path: Path) -> list[GoldenTicket]:
    cases: list[GoldenTicket] = []
    with path.open(encoding="utf-8") as fh:
        for lineno, line in enumerate(fh, start=1):
            line = line.strip()
            if not line or line.startswith("//"):
                continue
            try:
                cases.append(GoldenTicket.model_validate(json.loads(line)))
            except Exception as exc:
                raise ValueError(f"{path}:{lineno}: {exc}") from exc
    ids = [c.id for c in cases]
    if len(ids) != len(set(ids)):
        raise ValueError(f"{path}: duplicate case ids")
    return cases


def sync_cases(session: Session, tenant: TenantContext, cases: list[GoldenTicket]) -> int:
    """Upsert golden cases into eval_cases, keyed by (tenant_id, case_key)."""
    existing = {
        c.case_key: c
        for c in session.scalars(select(EvalCase).where(EvalCase.tenant_id == tenant.tenant_id))
    }
    for case in cases:
        row = existing.get(case.id) or EvalCase(tenant_id=tenant.tenant_id, case_key=case.id)
        row.subject = case.subject
        row.body = case.body
        row.expected_intent = case.expected_intent.value
        row.expected_urgency = case.expected_urgency.value
        row.expected_language = case.language
        row.expected_tools = list(case.expected_tools)
        row.expected_sources = list(case.expected_sources)
        row.requires_approval = case.requires_approval
        row.reference_answer = case.reference_answer
        row.tags = list(case.tags)
        session.add(row)
    session.flush()
    return len(cases)
