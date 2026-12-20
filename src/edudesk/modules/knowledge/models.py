"""Knowledge base storage: documents and their embedded, full-text-indexed chunks.

Vectors live in Postgres (pgvector) next to the business data rather than in a
separate vector database: one backup, one transaction boundary when re-ingesting a
document, and SQL joins/filters on tenant_id for free.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    Computed,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR
from sqlalchemy.orm import Mapped, mapped_column

from edudesk.core.db import Base, TenantScoped, Timestamped, UUIDPk

# Fixed by the schema. Providers are asked for exactly this many dimensions
# (OpenAI `dimensions=`, Gemini `output_dimensionality=`).
EMBEDDING_DIM = 1536
# The generated column and the query must use the same text-search configuration.
FTS_CONFIG = "english"

SEARCH_VECTOR_SQL = (
    f"setweight(to_tsvector('{FTS_CONFIG}'::regconfig, coalesce(heading, '')), 'A') || "
    f"setweight(to_tsvector('{FTS_CONFIG}'::regconfig, content), 'B')"
)


class KbDocument(UUIDPk, TenantScoped, Timestamped, Base):
    __tablename__ = "kb_documents"
    __table_args__ = (
        UniqueConstraint("tenant_id", "source_uri", name="uq_kb_documents_tenant_source"),
    )

    source_uri: Mapped[str] = mapped_column(String(500), nullable=False)
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    language: Mapped[str] = mapped_column(String(8), server_default="en", nullable=False)
    # sha256 of the raw content: ingestion skips unchanged documents (idempotent re-runs).
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    embedding_model: Mapped[str] = mapped_column(String(100), nullable=False)
    metadata_: Mapped[dict[str, Any]] = mapped_column(
        "metadata", JSONB, server_default="{}", nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class KbChunk(UUIDPk, TenantScoped, Timestamped, Base):
    __tablename__ = "kb_chunks"
    __table_args__ = (
        UniqueConstraint("document_id", "chunk_index", name="uq_kb_chunks_document_index"),
        # Approximate nearest neighbour on cosine distance. HNSW over IVFFlat: no training
        # step, and good recall on a table that grows by small inserts.
        Index(
            "ix_kb_chunks_embedding_hnsw",
            "embedding",
            postgresql_using="hnsw",
            postgresql_with={"m": 16, "ef_construction": 64},
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
        Index("ix_kb_chunks_search_vector", "search_vector", postgresql_using="gin"),
    )

    document_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("kb_documents.id", ondelete="CASCADE"), index=True, nullable=False
    )
    chunk_index: Mapped[int] = mapped_column(Integer, nullable=False)
    heading: Mapped[str | None] = mapped_column(String(500))
    content: Mapped[str] = mapped_column(Text, nullable=False)
    token_count: Mapped[int] = mapped_column(Integer, nullable=False)
    embedding: Mapped[list[float]] = mapped_column(Vector(EMBEDDING_DIM), nullable=False)
    # Kept in sync by Postgres itself, so the application can never forget to update it.
    search_vector: Mapped[Any] = mapped_column(
        TSVECTOR, Computed(SEARCH_VECTOR_SQL, persisted=True)
    )
