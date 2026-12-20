from pathlib import Path

import pytest
from sqlalchemy import func, select, text

from edudesk.modules.knowledge.ingestion import IngestStatus, ingest_directory, ingest_document
from edudesk.modules.knowledge.models import KbChunk, KbDocument

pytestmark = pytest.mark.integration


def test_ingest_directory_is_idempotent(db_session, make_tenant, embedder, kb_dir: Path) -> None:
    tenant, _ = make_tenant()
    first = ingest_directory(db_session, tenant, kb_dir, embedder=embedder)
    n_files = len(list(kb_dir.rglob("*.md")))
    assert len(first) == n_files
    assert {r.status for r in first} == {IngestStatus.CREATED}
    chunks = db_session.scalar(select(func.count()).select_from(KbChunk))
    assert chunks >= n_files

    second = ingest_directory(db_session, tenant, kb_dir, embedder=embedder)
    assert {r.status for r in second} == {IngestStatus.UNCHANGED}
    assert db_session.scalar(select(func.count()).select_from(KbChunk)) == chunks


def test_changed_document_replaces_its_chunks(db_session, make_tenant, embedder) -> None:
    tenant, _ = make_tenant()
    v1 = "# Doc\n\n## A\n\nalpha text\n\n## B\n\nbeta text"
    r1 = ingest_document(db_session, tenant, source_uri="x.md", raw_content=v1, embedder=embedder)
    assert (r1.status, r1.chunks) == (IngestStatus.CREATED, 2)

    r2 = ingest_document(
        db_session,
        tenant,
        source_uri="x.md",
        raw_content="# Doc\n\nonly gamma now",
        embedder=embedder,
    )
    assert (r2.status, r2.chunks) == (IngestStatus.UPDATED, 1)
    assert r2.document_id == r1.document_id
    contents = db_session.scalars(
        select(KbChunk.content).where(KbChunk.tenant_id == tenant.tenant_id)
    ).all()
    assert contents == ["only gamma now"]


def test_generated_tsvector_is_populated(db_session, make_tenant, embedder) -> None:
    tenant, _ = make_tenant()
    ingest_document(
        db_session,
        tenant,
        source_uri="r.md",
        raw_content="# Refunds\n\n## Timeline\n\nRefunds take seven working days.",
        embedder=embedder,
    )
    matched = db_session.scalar(
        text(
            "SELECT count(*) FROM kb_chunks WHERE tenant_id = :t "
            "AND search_vector @@ to_tsquery('english', 'refunded & timeline')"
        ),
        {"t": tenant.tenant_id},
    )
    assert matched == 1  # stemming: refunded -> refund; heading is indexed too


def test_same_source_uri_is_independent_per_tenant(db_session, make_tenant, embedder) -> None:
    a, _ = make_tenant()
    b, _ = make_tenant()
    for t in (a, b):
        ingest_document(
            db_session, t, source_uri="same.md", raw_content="# S\n\nhello", embedder=embedder
        )
    assert (
        db_session.scalar(
            select(func.count()).select_from(KbDocument).where(KbDocument.source_uri == "same.md")
        )
        == 2
    )
