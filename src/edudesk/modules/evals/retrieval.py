"""Retrieval eval: does hybrid search surface the right KB article for a ticket?

Metrics are computed at the document level (a ticket is answered by an article, and
several chunks of one article shouldn't count twice):
- hit@k: at least one expected document in the top k
- recall@k: share of the expected documents found in the top k
- MRR: mean of 1/rank of the first expected document (0 if absent)
"""

from __future__ import annotations

import os
import subprocess
import uuid
from dataclasses import asdict, dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from edudesk.modules.evals.dataset import GoldenTicket
from edudesk.modules.evals.models import EvalCase, EvalResult
from edudesk.modules.knowledge.embeddings import Embedder
from edudesk.modules.knowledge.search import SearchMode, hybrid_search
from edudesk.modules.tenants.service import TenantContext


@dataclass(frozen=True, slots=True)
class CaseScore:
    case_id: str
    hit: bool
    recall: float
    reciprocal_rank: float
    expected: list[str]
    retrieved: list[str]


@dataclass(slots=True)
class RetrievalReport:
    mode: str
    k: int
    cases: int
    hit_at_k: float
    recall_at_k: float
    mrr: float
    per_case: list[CaseScore] = field(default_factory=list)

    def summary(self) -> dict[str, object]:
        d = asdict(self)
        d.pop("per_case")
        d["misses"] = [c.case_id for c in self.per_case if not c.hit]
        return d


def score_case(case_id: str, expected: list[str], retrieved: list[str], k: int) -> CaseScore:
    top = retrieved[:k]
    exp = set(expected)
    found = exp.intersection(top)
    rr = next((1.0 / i for i, doc in enumerate(top, start=1) if doc in exp), 0.0)
    return CaseScore(
        case_id=case_id,
        hit=bool(found),
        recall=len(found) / len(exp) if exp else 0.0,
        reciprocal_rank=rr,
        expected=sorted(exp),
        retrieved=top,
    )


def aggregate(mode: str, k: int, scores: list[CaseScore]) -> RetrievalReport:
    n = len(scores) or 1
    return RetrievalReport(
        mode=mode,
        k=k,
        cases=len(scores),
        hit_at_k=round(sum(s.hit for s in scores) / n, 4),
        recall_at_k=round(sum(s.recall for s in scores) / n, 4),
        mrr=round(sum(s.reciprocal_rank for s in scores) / n, 4),
        per_case=scores,
    )


def current_git_sha() -> str | None:
    if sha := os.environ.get("GITHUB_SHA"):
        return sha
    try:
        out = subprocess.run(
            ["git", "rev-parse", "HEAD"],  # noqa: S607 - fixed argv, no shell
            capture_output=True,
            text=True,
            check=True,
            timeout=5,
        )
        return out.stdout.strip() or None
    except (OSError, subprocess.SubprocessError):
        return None


def run_retrieval_eval(
    session: Session,
    tenant: TenantContext,
    cases: list[GoldenTicket],
    *,
    embedder: Embedder,
    k: int = 5,
    mode: SearchMode = SearchMode.HYBRID,
    candidate_k: int = 20,
    rrf_k: int = 60,
    persist: bool = True,
) -> RetrievalReport:
    scored_cases = [c for c in cases if c.expected_sources]
    run_id = uuid.uuid4()
    case_rows = {
        r.case_key: r.id
        for r in session.scalars(select(EvalCase).where(EvalCase.tenant_id == tenant.tenant_id))
    }
    sha = current_git_sha()
    scores: list[CaseScore] = []
    for case in scored_cases:
        # Over-fetch chunks so that k distinct documents survive de-duplication.
        hits = hybrid_search(
            session,
            tenant,
            case.query,
            embedder=embedder,
            top_k=k * 4,
            candidate_k=max(candidate_k, k * 4),
            rrf_k=rrf_k,
            mode=mode,
        )
        docs = list(dict.fromkeys(h.source_uri for h in hits))
        score = score_case(case.id, case.expected_sources, docs, k)
        scores.append(score)
        if persist and case.id in case_rows:
            session.add(
                EvalResult(
                    tenant_id=tenant.tenant_id,
                    run_id=run_id,
                    suite=f"retrieval:{mode.value}",
                    eval_case_id=case_rows[case.id],
                    git_sha=sha,
                    config={
                        "k": k,
                        "candidate_k": candidate_k,
                        "rrf_k": rrf_k,
                        "embedding_model": embedder.model_name,
                    },
                    passed=score.hit,
                    score=score.reciprocal_rank,
                    details={
                        "expected": score.expected,
                        "retrieved": score.retrieved,
                        "recall": score.recall,
                    },
                )
            )
    session.flush()
    return aggregate(mode.value, k, scores)
