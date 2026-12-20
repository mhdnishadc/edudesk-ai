"""Eval history for the console: one row per suite run, and per-case details."""

from __future__ import annotations

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from edudesk.core.db import get_db
from edudesk.modules.evals.agent import latest_runs
from edudesk.modules.evals.models import EvalCase, EvalResult
from edudesk.modules.tenants.deps import CurrentTenant

router = APIRouter(prefix="/v1/evals", tags=["evals"])


@router.get("/runs")
def runs(
    tenant: CurrentTenant, limit: Annotated[int, Query(ge=1, le=100)] = 20
) -> list[dict[str, Any]]:
    return latest_runs(tenant, limit)


@router.get("/runs/{run_id}")
def run_detail(
    run_id: uuid.UUID, tenant: CurrentTenant, db: Session = Depends(get_db)
) -> list[dict[str, Any]]:
    rows = db.execute(
        select(EvalResult, EvalCase.case_key, EvalCase.subject)
        .join(EvalCase, EvalCase.id == EvalResult.eval_case_id)
        .where(EvalResult.tenant_id == tenant.tenant_id, EvalResult.run_id == run_id)
        .order_by(EvalCase.case_key)
    ).all()
    return [
        {
            "case": key,
            "subject": subject,
            "suite": r.suite,
            "passed": r.passed,
            "score": r.score,
            "details": r.details,
        }
        for r, key, subject in rows
    ]
