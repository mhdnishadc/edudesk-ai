from pathlib import Path

import pytest
from sqlalchemy import func, select

from edudesk.modules.evals.dataset import load_golden, sync_cases
from edudesk.modules.evals.models import EvalCase, EvalResult
from edudesk.modules.evals.retrieval import run_retrieval_eval
from edudesk.modules.knowledge.ingestion import ingest_directory
from edudesk.modules.knowledge.search import SearchMode

pytestmark = pytest.mark.integration

# Floor for the offline (lexical) fake embedder, which cannot match the non-English
# tickets against English articles. Real embeddings are measured by `edudesk eval retrieval`.
MIN_HIT_AT_5 = 0.75


def test_retrieval_eval_end_to_end(
    db_session, make_tenant, embedder, kb_dir: Path, golden_path: Path
) -> None:
    tenant, _ = make_tenant()
    ingest_directory(db_session, tenant, kb_dir, embedder=embedder)
    cases = load_golden(golden_path)
    assert sync_cases(db_session, tenant, cases) == len(cases)
    sync_cases(db_session, tenant, cases)  # upsert: still one row per case
    assert db_session.scalar(
        select(func.count()).select_from(EvalCase).where(EvalCase.tenant_id == tenant.tenant_id)
    ) == len(cases)

    report = run_retrieval_eval(
        db_session, tenant, cases, embedder=embedder, k=5, mode=SearchMode.HYBRID
    )
    assert report.cases == sum(1 for c in cases if c.expected_sources)
    assert report.hit_at_k >= MIN_HIT_AT_5, report.summary()
    assert (
        db_session.scalar(
            select(func.count())
            .select_from(EvalResult)
            .where(EvalResult.tenant_id == tenant.tenant_id)
        )
        == report.cases
    )
