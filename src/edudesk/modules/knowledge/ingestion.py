"""Knowledge-base ingestion: parse, chunk, embed, store. Idempotent per document.

Re-running ingestion over the same files is a no-op (the content hash is unchanged).
A changed document has its chunks replaced inside the caller's transaction, so search
never sees half a document.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from edudesk.core.logging import get_logger
from edudesk.modules.knowledge.chunking import chunk_markdown, parse_markdown
from edudesk.modules.knowledge.embeddings import Embedder
from edudesk.modules.knowledge.models import KbChunk, KbDocument
from edudesk.modules.tenants.service import TenantContext

log = get_logger(__name__)


class IngestStatus(StrEnum):
    CREATED = "created"
    UPDATED = "updated"
    UNCHANGED = "unchanged"


@dataclass(frozen=True, slots=True)
class IngestResult:
    source_uri: str
    status: IngestStatus
    chunks: int
    document_id: str


def content_hash(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def embedding_input(title: str, heading: str | None, content: str) -> str:
    """Contextual embedding: prefix the chunk with its document title and heading path.
    A chunk saying "it takes 3-5 working days" is useless without "Refunds > Timeline"."""
    context = f"{title} > {heading}" if heading else title
    return f"{context}\n\n{content}"


def ingest_document(
    session: Session,
    tenant: TenantContext,
    *,
    source_uri: str,
    raw_content: str,
    embedder: Embedder,
    max_tokens: int = 350,
    overlap_tokens: int = 50,
    fallback_title: str | None = None,
) -> IngestResult:
    parsed = parse_markdown(raw_content, fallback_title=fallback_title or source_uri)
    digest = content_hash(raw_content)

    doc = session.scalar(
        select(KbDocument).where(
            KbDocument.tenant_id == tenant.tenant_id, KbDocument.source_uri == source_uri
        )
    )
    if doc and doc.content_hash == digest and doc.embedding_model == embedder.model_name:
        return IngestResult(source_uri, IngestStatus.UNCHANGED, 0, str(doc.id))

    chunks = chunk_markdown(parsed.body, max_tokens=max_tokens, overlap_tokens=overlap_tokens)
    # Embed before touching the database: a provider failure leaves the old version intact.
    vectors = embedder.embed_documents(
        [embedding_input(parsed.title, c.heading, c.content) for c in chunks]
    )

    status = IngestStatus.UPDATED if doc else IngestStatus.CREATED
    if doc is None:
        doc = KbDocument(tenant_id=tenant.tenant_id, source_uri=source_uri)
        session.add(doc)
    doc.title = parsed.title
    doc.language = parsed.metadata.get("language", "en")[:8]
    doc.content_hash = digest
    doc.embedding_model = embedder.model_name
    doc.metadata_ = parsed.metadata
    session.flush()

    session.execute(delete(KbChunk).where(KbChunk.document_id == doc.id))
    session.add_all(
        KbChunk(
            tenant_id=tenant.tenant_id,
            document_id=doc.id,
            chunk_index=c.index,
            heading=c.heading[:500] if c.heading else None,
            content=c.content,
            token_count=c.token_count,
            embedding=vec,
        )
        for c, vec in zip(chunks, vectors, strict=True)
    )
    session.flush()
    log.info("kb.ingested", source_uri=source_uri, status=status.value, chunks=len(chunks))
    return IngestResult(source_uri, status, len(chunks), str(doc.id))


def ingest_directory(
    session: Session,
    tenant: TenantContext,
    root: Path,
    *,
    embedder: Embedder,
    max_tokens: int = 350,
    overlap_tokens: int = 50,
) -> list[IngestResult]:
    """Ingest every *.md file under root. source_uri is the POSIX path relative to root,
    so the same file keeps the same identity across machines and operating systems."""
    results: list[IngestResult] = []
    for path in sorted(root.rglob("*.md")):
        if path.name.lower() == "readme.md":
            continue
        rel = path.relative_to(root).as_posix()
        results.append(
            ingest_document(
                session,
                tenant,
                source_uri=rel,
                raw_content=path.read_text(encoding="utf-8"),
                embedder=embedder,
                max_tokens=max_tokens,
                overlap_tokens=overlap_tokens,
                fallback_title=path.stem.replace("-", " ").title(),
            )
        )
    return results
