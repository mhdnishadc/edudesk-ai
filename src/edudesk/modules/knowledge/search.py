"""Hybrid retrieval: pgvector (semantic) + Postgres full-text (lexical), fused with
Reciprocal Rank Fusion, then reranked.

Why hybrid? Support tickets are full of exact tokens that embeddings blur: invoice
numbers, error codes such as "ERR-402", product names such as "Timetable Builder".
Full-text search nails those. Embeddings handle paraphrase ("can't log in" vs
"password reset"). RRF combines the two rankings without calibrating their
incomparable scores (cosine distance against ts_rank).
"""

from __future__ import annotations

import uuid
from collections.abc import Hashable, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol

from sqlalchemy import func, literal_column, select
from sqlalchemy.orm import Session

from edudesk.core.text import WORD_RE
from edudesk.modules.knowledge.embeddings import Embedder
from edudesk.modules.knowledge.models import FTS_CONFIG, KbChunk, KbDocument
from edudesk.modules.tenants.service import TenantContext

_TOKEN_RE = WORD_RE
_MAX_QUERY_TERMS = 64


class SearchMode(StrEnum):
    HYBRID = "hybrid"
    VECTOR = "vector"
    FTS = "fts"


@dataclass(frozen=True, slots=True)
class SearchHit:
    chunk_id: uuid.UUID
    document_id: uuid.UUID
    source_uri: str
    title: str
    heading: str | None
    content: str
    score: float
    vector_rank: int | None
    fts_rank: int | None

    @property
    def citation(self) -> str:
        return f"{self.source_uri}#{self.heading}" if self.heading else self.source_uri


def reciprocal_rank_fusion[K: Hashable](
    rankings: Sequence[Sequence[K]], k: int = 60
) -> list[tuple[K, float]]:
    """score(d) = sum over rankings of 1 / (k + rank(d)), with rank starting at 1.

    k=60 is the constant from Cormack et al. (2009). A larger k flattens the advantage
    of the top ranks. Ties are broken by first appearance, so the output is deterministic."""
    scores: dict[K, float] = {}
    for ranking in rankings:
        for rank, item in enumerate(ranking, start=1):
            scores[item] = scores.get(item, 0.0) + 1.0 / (k + rank)
    return sorted(scores.items(), key=lambda kv: kv[1], reverse=True)


def build_or_tsquery(text: str) -> str | None:
    """Turn free text into an OR tsquery ("fee | receipt | missing").

    websearch_to_tsquery/plainto_tsquery AND every term together, which for a
    40-word ticket matches nothing. OR plus ts_rank_cd ranks by term overlap instead.
    Only letters and digits survive, so user text cannot inject tsquery operators."""
    seen: dict[str, None] = {}
    for tok in _TOKEN_RE.findall(text.lower()):
        if len(tok) > 1:
            seen.setdefault(tok, None)
    terms = list(seen)[:_MAX_QUERY_TERMS]
    return " | ".join(terms) if terms else None


class Reranker(Protocol):
    def rerank(self, query: str, hits: list[SearchHit], top_k: int) -> list[SearchHit]: ...


class PassthroughReranker:
    """Keeps the RRF order. The LLM / cross-encoder reranker (Week 2) plugs in here."""

    def rerank(self, query: str, hits: list[SearchHit], top_k: int) -> list[SearchHit]:
        return hits[:top_k]


def _vector_candidates(
    session: Session, tenant_id: uuid.UUID, qvec: list[float], k: int
) -> list[uuid.UUID]:
    stmt = (
        select(KbChunk.id)
        .where(KbChunk.tenant_id == tenant_id)
        .order_by(KbChunk.embedding.cosine_distance(qvec))
        .limit(k)
    )
    return list(session.scalars(stmt))


def _fts_candidates(session: Session, tenant_id: uuid.UUID, query: str, k: int) -> list[uuid.UUID]:
    tsquery_text = build_or_tsquery(query)
    if tsquery_text is None:
        return []
    tsq = func.to_tsquery(literal_column(f"'{FTS_CONFIG}'::regconfig"), tsquery_text)
    stmt = (
        select(KbChunk.id)
        .where(KbChunk.tenant_id == tenant_id, KbChunk.search_vector.op("@@")(tsq))
        .order_by(func.ts_rank_cd(KbChunk.search_vector, tsq).desc(), KbChunk.id)
        .limit(k)
    )
    return list(session.scalars(stmt))


def hybrid_search(
    session: Session,
    tenant: TenantContext,
    query: str,
    *,
    embedder: Embedder,
    top_k: int = 5,
    candidate_k: int = 20,
    rrf_k: int = 60,
    mode: SearchMode = SearchMode.HYBRID,
    reranker: Reranker | None = None,
) -> list[SearchHit]:
    query = query.strip()
    if not query:
        return []

    vec_ids: list[uuid.UUID] = []
    fts_ids: list[uuid.UUID] = []
    if mode in (SearchMode.HYBRID, SearchMode.VECTOR):
        vec_ids = _vector_candidates(
            session, tenant.tenant_id, embedder.embed_query(query), candidate_k
        )
    if mode in (SearchMode.HYBRID, SearchMode.FTS):
        fts_ids = _fts_candidates(session, tenant.tenant_id, query, candidate_k)

    fused = reciprocal_rank_fusion([r for r in (vec_ids, fts_ids) if r], k=rrf_k)
    if not fused:
        return []

    ids = [cid for cid, _ in fused]
    rows = session.execute(
        select(KbChunk, KbDocument.source_uri, KbDocument.title)
        .join(KbDocument, KbDocument.id == KbChunk.document_id)
        # The tenant filter again: defence in depth, even though the ids came from
        # tenant-filtered queries.
        .where(KbChunk.id.in_(ids), KbChunk.tenant_id == tenant.tenant_id)
    ).all()
    by_id = {chunk.id: (chunk, uri, title) for chunk, uri, title in rows}
    vec_rank = {cid: i for i, cid in enumerate(vec_ids, start=1)}
    fts_rank = {cid: i for i, cid in enumerate(fts_ids, start=1)}

    hits = [
        SearchHit(
            chunk_id=cid,
            document_id=by_id[cid][0].document_id,
            source_uri=by_id[cid][1],
            title=by_id[cid][2],
            heading=by_id[cid][0].heading,
            content=by_id[cid][0].content,
            score=round(score, 6),
            vector_rank=vec_rank.get(cid),
            fts_rank=fts_rank.get(cid),
        )
        for cid, score in fused
        if cid in by_id
    ]
    return (reranker or PassthroughReranker()).rerank(query, hits, top_k)


def dedupe_by_document(hits: list[SearchHit]) -> list[SearchHit]:
    """Keep the best chunk per document, for document-level metrics and citations."""
    seen: set[uuid.UUID] = set()
    out: list[SearchHit] = []
    for h in hits:
        if h.document_id not in seen:
            seen.add(h.document_id)
            out.append(h)
    return out
