"""HTTP surface of the knowledge module. tenant_id always comes from the API key."""

from __future__ import annotations

import uuid
from datetime import datetime
from functools import lru_cache
from typing import Annotated

from fastapi import APIRouter, Depends, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from edudesk.core.config import get_settings
from edudesk.core.db import get_db
from edudesk.modules.knowledge.embeddings import Embedder, build_embedder
from edudesk.modules.knowledge.ingestion import ingest_document
from edudesk.modules.knowledge.models import KbChunk, KbDocument
from edudesk.modules.knowledge.search import SearchMode, hybrid_search
from edudesk.modules.tenants.deps import CurrentTenant

router = APIRouter(prefix="/v1/kb", tags=["knowledge"])


@lru_cache
def get_embedder() -> Embedder:
    return build_embedder(get_settings())


class DocumentIn(BaseModel):
    source_uri: str = Field(min_length=1, max_length=500, examples=["fees/late-fees.md"])
    content: str = Field(min_length=1, max_length=500_000, description="Markdown")


class DocumentOut(BaseModel):
    document_id: uuid.UUID
    source_uri: str
    status: str
    chunks: int


class HitOut(BaseModel):
    chunk_id: uuid.UUID
    source_uri: str
    title: str
    heading: str | None
    content: str
    score: float
    vector_rank: int | None
    fts_rank: int | None
    citation: str


@router.post("/documents", status_code=status.HTTP_201_CREATED, response_model=DocumentOut)
def upsert_document(
    payload: DocumentIn,
    tenant: CurrentTenant,
    db: Session = Depends(get_db),
    embedder: Embedder = Depends(get_embedder),
) -> DocumentOut:
    s = get_settings()
    result = ingest_document(
        db,
        tenant,
        source_uri=payload.source_uri,
        raw_content=payload.content,
        embedder=embedder,
        max_tokens=s.chunk_max_tokens,
        overlap_tokens=s.chunk_overlap_tokens,
    )
    return DocumentOut(
        document_id=uuid.UUID(result.document_id),
        source_uri=result.source_uri,
        status=result.status.value,
        chunks=result.chunks,
    )


class DocumentSummary(BaseModel):
    document_id: uuid.UUID
    source_uri: str
    title: str
    chunks: int
    updated_at: datetime


@router.get("/documents", response_model=list[DocumentSummary])
def list_documents(tenant: CurrentTenant, db: Session = Depends(get_db)) -> list[DocumentSummary]:
    rows = db.execute(
        select(KbDocument, func.count(KbChunk.id))
        .outerjoin(KbChunk, KbChunk.document_id == KbDocument.id)
        .where(KbDocument.tenant_id == tenant.tenant_id)
        .group_by(KbDocument.id)
        .order_by(KbDocument.source_uri)
    ).all()
    return [
        DocumentSummary(
            document_id=d.id,
            source_uri=d.source_uri,
            title=d.title,
            chunks=n,
            updated_at=d.updated_at,
        )
        for d, n in rows
    ]


@router.get("/search", response_model=list[HitOut])
def search(
    tenant: CurrentTenant,
    q: Annotated[str, Query(min_length=1, max_length=2000)],
    k: Annotated[int, Query(ge=1, le=20)] = 5,
    mode: SearchMode = SearchMode.HYBRID,
    db: Session = Depends(get_db),
    embedder: Embedder = Depends(get_embedder),
) -> list[HitOut]:
    s = get_settings()
    hits = hybrid_search(
        db,
        tenant,
        q,
        embedder=embedder,
        top_k=k,
        candidate_k=s.search_candidate_k,
        rrf_k=s.rrf_k,
        mode=mode,
    )
    return [
        HitOut(
            chunk_id=h.chunk_id,
            source_uri=h.source_uri,
            title=h.title,
            heading=h.heading,
            content=h.content,
            score=h.score,
            vector_rank=h.vector_rank,
            fts_rank=h.fts_rank,
            citation=h.citation,
        )
        for h in hits
    ]
